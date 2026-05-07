from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database.models import User
from src.auth.dependencies import get_db
from src.rag.api.access import ensure_inquiry_access
from src.rag.api.deps import get_current_user, require_role
from src.rag.config import settings
from src.rag.services.dossie import DossieCompiler
from src.rag.services.inference.engine import MAX_CHUNKS_PER_INFERENCE
from src.rag.services.llm import DEFAULT_PROJECT_OBJECTIVE

router = APIRouter(prefix="/dossie", tags=["rag-dossie"])


def get_compiler() -> DossieCompiler:
    return DossieCompiler()


class LLMExplanation(BaseModel):
    status: str
    generated_by: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    is_ai_generated: bool = True
    text: str
    source_chunk_ids: list[str] = Field(default_factory=list)
    source_attribution: dict[str, Any] | None = None
    error: str | None = None


class TimelineEvent(BaseModel):
    event_id: str
    data: str | None = None
    fonte: str | None = None
    source_id: str | None = None
    source_type: str | None = None
    url: str | None = None
    titulo: str | None = None
    descricao: str
    chunk_ids: list[str] = Field(default_factory=list)
    trechos: list[str] = Field(default_factory=list)
    entidades: list[dict[str, Any]] = Field(default_factory=list)


class ScrapedPost(BaseModel):
    chunk_id: str | None = None
    source_id: str | None = None
    source_type: str | None = None
    fonte: str | None = None
    usuario_rede_social: str | None = None
    data: str | None = None
    url: str | None = None
    titulo: str | None = None
    texto: str
    entidades: list[dict[str, Any]] = Field(default_factory=list)
    source_attribution: dict[str, Any] | None = None
    explicacao_llm: LLMExplanation | None = None


class DossieResponse(BaseModel):
    alvo: dict[str, Any]
    inquiry_id: int
    collection_name: str
    objetivo_projeto: str
    resumo: dict[str, Any]
    vinculos: list[dict[str, Any]]
    postagens: list[ScrapedPost] = Field(default_factory=list)
    timeline: list[TimelineEvent]
    observacoes: list[str]


@router.get(
    "/{alvo_id}",
    response_model=DossieResponse,
    dependencies=[Depends(require_role("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR"))],
)
async def get_dossie(
    alvo_id: str,
    inquiry_id: Annotated[int, Query(ge=1)],
    compiler: Annotated[DossieCompiler, Depends(get_compiler)],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    target_entity_id: str | None = None,
    target_name: str | None = None,
    threshold: Annotated[float, Query(ge=0.0, le=1.0)] = 0.5,
    limit: Annotated[int, Query(ge=1, le=MAX_CHUNKS_PER_INFERENCE)] = 1000,
    include_explanations: bool = True,
    include_post_explanations: bool = True,
    post_explanation_limit: Annotated[int, Query(ge=0, le=50)] = settings.LLM_POST_EXPLANATION_LIMIT,
    objective: str = DEFAULT_PROJECT_OBJECTIVE,
) -> dict[str, Any]:
    """Compile RF05/RF06 RAG findings into a dossier-ready structure."""
    ensure_inquiry_access(db, inquiry_id=inquiry_id, user=user)
    return await compiler.compile(
        alvo_id=alvo_id,
        inquiry_id=inquiry_id,
        target_entity_id=target_entity_id,
        target_name=target_name,
        threshold=threshold,
        limit=limit,
        include_explanations=include_explanations,
        include_post_explanations=include_post_explanations,
        post_explanation_limit=post_explanation_limit,
        objective=objective,
    )
