"""FastAPI dossier endpoints — issue #88.

Exposes the async-generation entry point and the polling fallback that
mirrors :mod:`src.events.router`'s SSE stream.

Two endpoints:

- ``POST /api/dossiers`` — 202 Accepted. Validates inputs, audits the
  request, fires ``DOSSIER_GENERATION_STARTED``, and dispatches the
  generate_dossier Celery task. Returns the SSE + polling URLs the client
  should follow.
- ``GET /api/dossiers/{search_id}/status`` — Same RBAC as
  :func:`src.orchestration.router._check_read_rbac`: creator OR
  SUPERVISOR / ADMINISTRATOR. Returns ``pending`` while the worker hasn't
  flushed the row yet, the persisted ``Dossier.status`` afterwards.

The polling endpoint keys on ``search_id`` (not ``dossier_id``) because the
dossier row does not exist between accept and worker completion — keying on
the search lets the client poll across both windows without a 404 storm.
"""

from __future__ import annotations

import os

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from database.models import Dossier, Search, User
from src.audit import record_audit
from src.auth.dependencies import get_db, require_role
from src.dossier.schemas import (
    CreateDossierRequest,
    DossierAcceptedResponse,
    DossierStatusResponse,
)
from src.dossier.service import _VALID_CLASSIFICATIONS  # noqa: PLC2701
from src.events import EventType, publish_event

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["dossiers"])

_require_investigator = require_role("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR")
_PRIVILEGED_ROLES: frozenset[str] = frozenset({"SUPERVISOR", "ADMINISTRATOR"})


def get_dossier_dispatcher() -> object | None:
    """FastAPI dependency: resolve the Celery dispatcher for dossier generation.

    Mirrors :func:`src.orchestration.router.get_dispatcher`. Tests override
    this to capture the call without hitting Celery; production resolves
    ``src.queue.dossier_tasks.generate_dossier`` lazily so the import graph
    stays workable without a broker at module-load time. Returns ``None``
    if ``ORCHESTRATION_DISPATCH_DISABLED=1`` (the smoke-test escape hatch
    the orchestration router already honours).
    """
    if os.environ.get("ORCHESTRATION_DISPATCH_DISABLED") == "1":
        return None
    from src.queue.dossier_tasks import generate_dossier  # noqa: PLC0415

    return generate_dossier


@router.post(
    "/api/dossiers",
    response_model=DossierAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_dossier_endpoint(
    request: Request,
    payload: CreateDossierRequest,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
    dispatcher: object | None = Depends(get_dossier_dispatcher),
) -> DossierAcceptedResponse:
    """Accept a dossier-generation request and dispatch the worker.

    Status codes:

    - **422** — invalid classification (not in the allow-list)
    - **404** — search_id does not match any row
    - **403** — caller is not the search creator and not SUPERVISOR+
    - **409** — a dossier already exists for this search (1:1 per #74)
    - **202** — accepted, worker dispatched, follow ``stream_url``
    """
    if payload.classification not in _VALID_CLASSIFICATIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"invalid_classification:{payload.classification}",
        )

    search = db.get(Search, payload.search_id)
    if search is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="search_not_found")

    user_role = user.role.value if hasattr(user.role, "value") else user.role
    if search.created_by != user.id and user_role not in _PRIVILEGED_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    if db.query(Dossier).filter(Dossier.search_id == payload.search_id).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"dossier_already_exists_for_search:{payload.search_id}",
        )

    record_audit(
        db,
        action="dossier.generation_requested",
        target_table="dossiers",
        target_id=None,
        user_id=user.id,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        details={"search_id": payload.search_id, "classification": payload.classification},
    )

    publisher = getattr(request.app.state, "kafka_publisher", None)
    publish_event(
        publisher,
        event_type=EventType.DOSSIER_GENERATION_STARTED,
        search_id=payload.search_id,
        user_id=user.id,
        details={"classification": payload.classification, "phase": "accepted"},
    )

    if dispatcher is not None:
        # ``.delay`` for the live Celery task; tests override to a recorder.
        delay = getattr(dispatcher, "delay", dispatcher)
        delay(payload.search_id, user.id, payload.classification)

    return DossierAcceptedResponse(
        search_id=payload.search_id,
        status_url=f"/api/dossiers/{payload.search_id}/status",
        stream_url=f"/api/events/stream?search_id={payload.search_id}",
    )


@router.get("/api/dossiers/{search_id}/status", response_model=DossierStatusResponse)
def get_dossier_status_endpoint(
    search_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
) -> DossierStatusResponse:
    """Polling fallback. Always 200 while the search exists.

    Returns ``state="pending"`` between accept and worker flush so the
    client can keep polling without distinguishing 404-during-creation from
    404-search-missing. The search itself must exist (404 if not) so a
    typo'd id gets a clear error.
    """
    search = db.get(Search, search_id)
    if search is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="search_not_found")

    user_role = user.role.value if hasattr(user.role, "value") else user.role
    if search.created_by != user.id and user_role not in _PRIVILEGED_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    dossier = db.query(Dossier).filter(Dossier.search_id == search_id).first()
    if dossier is None:
        return DossierStatusResponse(search_id=search_id, state="pending")

    return DossierStatusResponse(
        search_id=search_id,
        state=dossier.status.lower(),
        dossier_id=dossier.id,
        classification=dossier.classification,
        sha256=dossier.sha256,
        created_at=dossier.created_at,
    )
