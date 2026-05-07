from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database.models import User
from src.auth.dependencies import get_db
from src.rag.api.access import ensure_inquiry_access
from src.rag.api.deps import get_current_user, require_role
from src.rag.services.dossie.compiler import MAX_TIMELINE_EVENTS, QdrantDossieRepository, TimelineBuilder
from src.rag.services.inference.engine import MAX_CHUNKS_PER_INFERENCE

router = APIRouter(prefix="/timeline", tags=["rag-timeline"])


def get_repository() -> QdrantDossieRepository:
    return QdrantDossieRepository()


def get_timeline_builder() -> TimelineBuilder:
    return TimelineBuilder()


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


class TimelineResponse(BaseModel):
    alvo_id: str
    inquiry_id: int
    collection_name: str
    total_eventos: int
    timeline: list[TimelineEvent]


@router.get(
    "/{alvo_id}",
    response_model=TimelineResponse,
    dependencies=[Depends(require_role("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR"))],
)
def get_timeline(
    alvo_id: str,
    inquiry_id: Annotated[int, Query(ge=1)],
    repository: Annotated[QdrantDossieRepository, Depends(get_repository)],
    timeline_builder: Annotated[TimelineBuilder, Depends(get_timeline_builder)],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    chunk_limit: Annotated[int, Query(ge=1, le=MAX_CHUNKS_PER_INFERENCE)] = 1000,
    event_limit: Annotated[int, Query(ge=1, le=MAX_TIMELINE_EVENTS)] = MAX_TIMELINE_EVENTS,
) -> dict[str, Any]:
    """Return the RF05 chronology of indexed OSINT findings for a target."""
    ensure_inquiry_access(db, inquiry_id=inquiry_id, user=user)
    collection_name = f"inquiry_{inquiry_id}_{alvo_id}"
    chunks = repository.load_chunks(alvo_id=alvo_id, collection_name=collection_name, limit=chunk_limit)
    timeline = timeline_builder.build(chunks, limit=event_limit)
    return {
        "alvo_id": alvo_id,
        "inquiry_id": inquiry_id,
        "collection_name": collection_name,
        "total_eventos": len(timeline),
        "timeline": timeline,
    }
