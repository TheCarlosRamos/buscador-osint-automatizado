from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from database.models import Role, Search, User
from src.auth.dependencies import get_db
from src.rag.api.deps import get_current_user, require_role
from src.rag.services.inference.engine import MAX_CHUNKS_PER_INFERENCE, LinkInferenceEngine

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/vinculos", tags=["vinculos"])


def get_engine() -> LinkInferenceEngine:
    return LinkInferenceEngine()


def _role_value(user: User) -> str:
    return user.role.value if isinstance(user.role, Role) else user.role


def _ensure_inquiry_access(db: Session, *, inquiry_id: int, user: User) -> None:
    role = _role_value(user)
    if role == Role.ADMINISTRATOR.value:
        return

    where_clauses = [Search.inquiry_id == inquiry_id]
    if role == Role.INVESTIGATOR.value:
        where_clauses.append(Search.created_by == user.id)
    elif role == Role.SUPERVISOR.value:
        if user.team_id is None:
            where_clauses.append(Search.created_by == user.id)
        else:
            where_clauses.append(or_(Search.created_by == user.id, User.team_id == user.team_id))
    else:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    stmt = select(Search.id).join(User, User.id == Search.created_by, isouter=True).where(*where_clauses).limit(1)
    if db.execute(stmt).first() is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="inquiry_not_in_scope")


class EvidenciaVinculo(BaseModel):
    chunk_id: str | None = None
    source_id: str | None = None
    fonte: str | None = None
    data: str | None = None
    regra: str
    texto: str


class VinculoInferido(BaseModel):
    pessoa_id: str
    nome: str
    score_vinculo: float = Field(ge=0.0, le=1.0)
    tipo_vinculo: str
    regras: list[str]
    fontes_distintas: list[str]
    contextos_comuns: list[str]
    entidades_relacionadas: list[str]
    evidencias: list[EvidenciaVinculo]


class VinculosResponse(BaseModel):
    alvo_id: str
    total_vinculos: int
    vinculos: list[VinculoInferido]


@router.get(
    "/{alvo_id}",
    response_model=VinculosResponse,
    dependencies=[Depends(require_role("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR"))],
)
def get_vinculos(
    alvo_id: str,
    inquiry_id: Annotated[int, Query(ge=1)],
    engine: Annotated[LinkInferenceEngine, Depends(get_engine)],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    target_entity_id: str | None = None,
    target_name: str | None = None,
    threshold: Annotated[float, Query(ge=0.0, le=1.0)] = 0.5,
    limit: Annotated[int, Query(ge=1, le=MAX_CHUNKS_PER_INFERENCE)] = 1000,
) -> dict[str, Any]:
    """
    Returns deterministic RF06 link inferences for an investigation target.
    """
    _ensure_inquiry_access(db, inquiry_id=inquiry_id, user=user)
    collection_name = f"inquiry_{inquiry_id}_{alvo_id}"
    logger.info("vinculos_requested", alvo_id=alvo_id, collection_name=collection_name, threshold=threshold)
    vinculos = engine.infer_links(
        alvo_id=alvo_id,
        collection_name=collection_name,
        target_entity_id=target_entity_id,
        target_name=target_name,
        threshold=threshold,
        limit=limit,
    )
    return {"alvo_id": alvo_id, "total_vinculos": len(vinculos), "vinculos": vinculos}
