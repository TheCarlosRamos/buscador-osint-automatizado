"""FastAPI dossier endpoints — issues #88, #65.

Endpoints:

- ``POST /api/dossiers`` — 202 Accepted (#88). Dispatch the worker.
- ``GET /api/dossiers`` — paginated list with filters + RBAC (#65).
- ``GET /api/dossiers/{dossier_id}`` — detail view + RBAC (#65).
- ``GET /api/dossiers/{search_id}/status`` — polling fallback (#88).
  **Keyed on ``search_id``**, not dossier_id, so the client can poll
  the gap between POST accept and worker create_dossier flush.

The list/detail RBAC scope (#163):

- ``INVESTIGATOR`` — only their own (``Dossier.generated_by == self.id``).
- ``SUPERVISOR`` — own + same-team investigators
  (``users.team_id == self.team_id``). SUPERVISOR with no team sees
  only their own (defensive default).
- ``ADMINISTRATOR`` — all dossiers.

The same scope predicate (:func:`src.dossier.service.can_view_dossier`)
is applied to list, detail, and PDF endpoints so visibility stays
consistent across all three.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from typing import Annotated

import structlog
from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import event
from sqlalchemy.orm import Session
from storage.client import get_s3_client
from storage.services import NOME_DO_BUCKET, gerar_url_download_dossier

from database.models import Dossier, Search, User
from src.audit import record_audit
from src.auth.dependencies import get_db, require_role
from src.dossier.schemas import (
    ApproveDossierRequest,
    CreateDossierRequest,
    DossierAcceptedResponse,
    DossierApproveResponse,
    DossierDetailResponse,
    DossierDownloadResponse,
    DossierListItemResponse,
    DossierListResponse,
    DossierRevisionAcceptedResponse,
    DossierStatusResponse,
    DossierVersionHistoryResponse,
    ReviseDossierRequest,
)
from src.dossier.service import (
    _VALID_CLASSIFICATIONS,  # noqa: PLC2701
    InvalidDossierRevisionStateError,
    InvalidRevisionTargetsError,
    UnknownDossierError,
    approve_dossier,
    can_view_dossier,
    get_dossier_detail,
    list_dossier_versions_for_search,
    list_dossiers,
    request_dossier_revision,
)
from src.events import EventType, publish_event

# TTL for the presigned dossier-download URL. Issue #154 caps at 5 min;
# short enough that an intercepted URL has limited blast radius, long
# enough that a slow user click still works.
_DOWNLOAD_URL_TTL_SECONDS = 300

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["dossiers"])

_require_investigator = require_role("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR")


def _dispatch_after_commit(db: Session, dispatcher: object | None, *args: object) -> None:
    """Run a Celery dispatch only after the surrounding DB commit succeeds.

    The request-scoped session commits in ``get_db`` teardown, after the route
    function returns. Revision requests create the new dossier row with
    ``flush()`` only, so dispatching immediately can let a worker race ahead of
    the eventual commit and miss the ``dossier_id`` entirely. Registering a
    one-shot ``after_commit`` hook keeps the queue handoff aligned with durable
    state.
    """
    if dispatcher is None:
        return

    delay = getattr(dispatcher, "delay", dispatcher)

    def _run_after_commit(_session: Session) -> None:
        delay(*args)

    event.listen(db, "after_commit", _run_after_commit, once=True)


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


def get_dossier_revision_dispatcher() -> object | None:
    """FastAPI dependency: resolve the async worker for dossier revisions."""
    if os.environ.get("ORCHESTRATION_DISPATCH_DISABLED") == "1":
        return None
    from src.queue.dossier_tasks import generate_dossier_revision  # noqa: PLC0415

    return generate_dossier_revision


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
    - **403** — caller is outside the role's RBAC scope (per
      :func:`can_view_dossier`, applied here against the search's
      creator). Mirrors list/detail/pdf scope so SUPERVISOR can only
      generate dossiers for same-team investigators (#163).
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
    creator_team_id: int | None = None
    if search.created_by is not None:
        creator = db.get(User, search.created_by)
        creator_team_id = creator.team_id if creator is not None else None
    if not can_view_dossier(
        requester_role=user_role,
        requester_id=user.id,
        requester_team_id=user.team_id,
        owner_id=search.created_by,
        owner_team_id=creator_team_id,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    if (
        db.query(Dossier).filter(Dossier.search_id == payload.search_id, Dossier.is_latest_version.is_(True)).first()
        is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"latest_dossier_already_exists_for_search:{payload.search_id}",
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

    _dispatch_after_commit(db, dispatcher, payload.search_id, user.id, payload.classification)

    return DossierAcceptedResponse(
        search_id=payload.search_id,
        status_url=f"/api/dossiers/{payload.search_id}/status",
        stream_url=f"/api/events/stream?search_id={payload.search_id}",
    )


@router.post(
    "/api/searches/{search_id}/dossiers/{dossier_id}/revise",
    response_model=DossierRevisionAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def revise_dossier_endpoint(
    search_id: int,
    dossier_id: int,
    request: Request,
    payload: ReviseDossierRequest,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
    dispatcher: object | None = Depends(get_dossier_revision_dispatcher),
) -> DossierRevisionAcceptedResponse:
    """Accept a dossier revision request and queue the new version generation."""
    search = db.get(Search, search_id)
    if search is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="search_not_found")

    user_role = user.role.value if hasattr(user.role, "value") else user.role
    creator_team_id: int | None = None
    if search.created_by is not None:
        creator = db.get(User, search.created_by)
        creator_team_id = creator.team_id if creator is not None else None
    if not can_view_dossier(
        requester_role=user_role,
        requester_id=user.id,
        requester_team_id=user.team_id,
        owner_id=search.created_by,
        owner_team_id=creator_team_id,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    try:
        revised = request_dossier_revision(
            db,
            search_id=search_id,
            dossier_id=dossier_id,
            requested_by_user_id=user.id,
            justification=payload.justification,
            excluded_evidence_ids=payload.excluded_evidence_ids,
            excluded_result_ids=payload.excluded_result_ids,
        )
    except UnknownDossierError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="dossier_not_found") from exc
    except InvalidDossierRevisionStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except InvalidRevisionTargetsError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    publisher = getattr(request.app.state, "kafka_publisher", None)
    publish_event(
        publisher,
        event_type=EventType.DOSSIER_GENERATION_STARTED,
        search_id=search_id,
        dossier_id=revised.id,
        user_id=user.id,
        details={
            "classification": revised.classification,
            "phase": "revision_requested",
            "revised_from_dossier_id": dossier_id,
            "excluded_evidence_ids": payload.excluded_evidence_ids,
            "excluded_result_ids": payload.excluded_result_ids,
        },
    )

    _dispatch_after_commit(db, dispatcher, revised.id)

    return DossierRevisionAcceptedResponse(
        search_id=search_id,
        dossier_id=revised.id,
        revised_from_dossier_id=dossier_id,
        status_url=f"/api/dossiers/{search_id}/status",
        stream_url=f"/api/events/stream?search_id={search_id}",
    )


@router.post(
    "/api/searches/{search_id}/dossiers/{dossier_id}/approve",
    response_model=DossierApproveResponse,
    status_code=status.HTTP_200_OK,
)
def approve_dossier_endpoint(
    search_id: int,
    dossier_id: int,
    request: Request,
    payload: ApproveDossierRequest,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
) -> DossierApproveResponse:
    """Approve a dossier without creating a new revision.

    Marks the dossier as approved in its revision_metadata, sets
    search.status = 'approved', and enqueues PDF re-generation so the
    downloaded PDF reflects the approval.
    """
    search = db.get(Search, search_id)
    if search is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="search_not_found")

    user_role = user.role.value if hasattr(user.role, "value") else user.role
    creator_team_id: int | None = None
    if search.created_by is not None:
        creator = db.get(User, search.created_by)
        creator_team_id = creator.team_id if creator is not None else None
    if not can_view_dossier(
        requester_role=user_role,
        requester_id=user.id,
        requester_team_id=user.team_id,
        owner_id=search.created_by,
        owner_team_id=creator_team_id,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    # Four-eyes principle (#334 / #336): the agent who created the search
    # (and therefore generated the dossier) must not be the one who approves
    # it. Self-approval breaks the chain-of-custody segregation of duties
    # required for evidentiary value (CPP Art. 158-B). Records the denied
    # attempt before raising so the probe shows up in the audit trail.
    if search.created_by is not None and search.created_by == user.id:
        record_audit(
            db,
            action="dossier.self_approval_denied",
            target_table="dossiers",
            target_id=dossier_id,
            user_id=user.id,
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
            details={
                "search_id": search_id,
                "reason": "four_eyes_segregation_of_duties",
            },
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="self_approval_forbidden",
        )

    try:
        dossier, approved_at = approve_dossier(
            db,
            search_id=search_id,
            dossier_id=dossier_id,
            approved_by_user_id=user.id,
            notes=payload.notes,
        )
    except UnknownDossierError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="dossier_not_found") from exc
    except InvalidDossierRevisionStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    publisher = getattr(request.app.state, "kafka_publisher", None)
    publish_event(
        publisher,
        event_type=EventType.DOSSIER_GENERATION_STARTED,
        search_id=search_id,
        dossier_id=dossier.id,
        user_id=user.id,
        details={"phase": "approval", "approved_at": approved_at},
    )

    # Re-generate the PDF so the downloaded file reflects the approval stamp.
    def _dispatch_regen(_session: object) -> None:
        from src.queue.dossier_tasks import regenerate_approved_dossier_pdf  # noqa: PLC0415

        regenerate_approved_dossier_pdf.delay(dossier.id)

    event.listen(db, "after_commit", _dispatch_regen, once=True)

    return DossierApproveResponse(
        search_id=search_id,
        dossier_id=dossier.id,
        approved_at=approved_at,
    )


@router.get("/api/searches/{search_id}/dossiers", response_model=DossierVersionHistoryResponse)
def list_dossier_versions_endpoint(
    search_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
) -> DossierVersionHistoryResponse:
    """List all dossier versions for a search, including superseded PDFs."""
    search = db.get(Search, search_id)
    if search is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="search_not_found")

    user_role = user.role.value if hasattr(user.role, "value") else user.role
    creator_team_id: int | None = None
    if search.created_by is not None:
        creator = db.get(User, search.created_by)
        creator_team_id = creator.team_id if creator is not None else None
    if not can_view_dossier(
        requester_role=user_role,
        requester_id=user.id,
        requester_team_id=user.team_id,
        owner_id=search.created_by,
        owner_team_id=creator_team_id,
    ):
        record_audit(
            db,
            action="dossier.access_denied",
            target_table="dossiers",
            target_id=None,
            user_id=user.id,
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
            details={
                "requester_role": user_role,
                "owner_id": search.created_by,
                "endpoint": "GET /api/searches/{search_id}/dossiers",
                "search_id": search_id,
            },
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    return DossierVersionHistoryResponse(items=list_dossier_versions_for_search(db, search_id))


_FRONTEND_STATUS_VALUES: frozenset[str] = frozenset({"completed", "in_progress", "failed"})


@router.get("/api/dossiers", response_model=DossierListResponse)
def list_dossiers_endpoint(
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    sort_direction: Annotated[str, Query(pattern="^(asc|desc)$")] = "desc",
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    inquiry_number: str | None = None,
    search_terms: str | None = None,
    text_search: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
) -> DossierListResponse:
    """Paginated dossier list (#65) with role-scoped visibility.

    INVESTIGATOR sees only ``Dossier.generated_by == self.id``;
    SUPERVISOR / ADMINISTRATOR see everything. The frontend already
    expects the ``{items, total, page, page_size}`` envelope from
    :func:`mapRealListEnvelope` (``frontend/src/api/dossiers.ts``).
    """
    if status_filter is not None and status_filter not in _FRONTEND_STATUS_VALUES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"invalid_status:{status_filter}",
        )

    user_role = user.role.value if hasattr(user.role, "value") else user.role
    items, total = list_dossiers(
        db,
        requester_id=user.id,
        requester_role=user_role,
        requester_team_id=user.team_id,
        page=page,
        page_size=page_size,
        sort_direction=sort_direction,
        date_from=date_from,
        date_to=date_to,
        inquiry_number=inquiry_number,
        search_terms=search_terms,
        text_search=text_search,
        status_filter=status_filter,
    )

    return DossierListResponse(
        items=[DossierListItemResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/api/dossiers/{dossier_id}", response_model=DossierDetailResponse)
def get_dossier_detail_endpoint(
    dossier_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
) -> DossierDetailResponse:
    """Detail view for one dossier (#65, #155, #163).

    Status codes:

    - **404** — dossier_id does not match any row
    - **403** — caller is outside the role's RBAC scope (per
      :func:`can_view_dossier`)
    - **200** — full detail envelope (see :class:`DossierDetailResponse`)

    On 403, writes a ``dossier.access_denied`` audit row (#155) before
    raising so a pattern of probes is detectable by Wazuh / a manual
    audit-log scan. The body intentionally returns ``insufficient_role``
    (not the owner id) to avoid leaking existence + ownership info.
    """
    detail = get_dossier_detail(db, dossier_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="dossier_not_found")

    payload, owner_id, owner_team_id = detail
    user_role = user.role.value if hasattr(user.role, "value") else user.role
    if not can_view_dossier(
        requester_role=user_role,
        requester_id=user.id,
        requester_team_id=user.team_id,
        owner_id=owner_id,
        owner_team_id=owner_team_id,
    ):
        record_audit(
            db,
            action="dossier.access_denied",
            target_table="dossiers",
            target_id=dossier_id,
            user_id=user.id,
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
            details={
                "requester_role": user_role,
                "owner_id": owner_id,
                "endpoint": "GET /api/dossiers/{dossier_id}",
            },
        )
        # Commit the audit row BEFORE raising — otherwise the request's
        # session-rollback path (triggered by HTTPException) wipes it,
        # defeating the purpose of recording the probe.
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    return DossierDetailResponse.model_validate(payload)


@router.get("/api/dossiers/{dossier_id}/pdf", response_model=DossierDownloadResponse)
def get_dossier_pdf_endpoint(
    dossier_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
) -> DossierDownloadResponse:
    """Issue presigned MinIO URL for the dossier PDF (#154, #163).

    Status codes:

    - **404** — dossier_id does not match any row
    - **403** — caller is outside the role's RBAC scope (per
      :func:`can_view_dossier`); writes ``dossier.access_denied`` audit
      row (#155).
    - **410** — dossier metadata exists but the storage object is gone
                (object lock window may have expired in non-prod, or
                someone deleted the object out of band)
    - **200** — ``{download_url, expires_at}``

    Writes a ``dossier.download`` audit row BEFORE issuing the URL so a
    request that doesn't fulfill (browser closes, network blip) still
    leaves a chain-of-custody trace per CPP Art. 158 expectations.
    """
    detail = get_dossier_detail(db, dossier_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="dossier_not_found")

    payload, owner_id, owner_team_id = detail
    user_role = user.role.value if hasattr(user.role, "value") else user.role
    if not can_view_dossier(
        requester_role=user_role,
        requester_id=user.id,
        requester_team_id=user.team_id,
        owner_id=owner_id,
        owner_team_id=owner_team_id,
    ):
        record_audit(
            db,
            action="dossier.access_denied",
            target_table="dossiers",
            target_id=dossier_id,
            user_id=user.id,
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
            details={
                "requester_role": user_role,
                "owner_id": owner_id,
                "endpoint": "GET /api/dossiers/{dossier_id}/pdf",
            },
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    # Reload the row to get ``storage_path`` (the detail dict doesn't
    # carry it — that's a chain-of-custody surface, not a UI field).
    dossier = db.get(Dossier, dossier_id)
    storage_path = dossier.storage_path if dossier is not None else None
    if not storage_path:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="storage_object_missing")

    # Audit BEFORE issuing the URL so the trail captures intent even if
    # MinIO ends up returning the object to a tab the user never opened.
    record_audit(
        db,
        action="dossier.download",
        target_table="dossiers",
        target_id=dossier_id,
        user_id=user.id,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        details={
            "storage_path": storage_path,
            "ttl_seconds": _DOWNLOAD_URL_TTL_SECONDS,
            "sha256": dossier.sha256 if dossier is not None else None,
        },
    )

    inquiry_number = (
        payload.get("inquiry_number") if isinstance(payload, dict) else getattr(payload, "inquiry_number", None)
    )
    safe_inquiry = (inquiry_number or "").replace("/", "-").replace("\\", "-").strip("-") or f"dossier-{dossier_id}"
    pdf_filename = f"dossie_{safe_inquiry}.pdf"

    download_url = gerar_url_download_dossier(
        storage_path,
        ttl_seconds=_DOWNLOAD_URL_TTL_SECONDS,
        filename=pdf_filename,
    )
    if download_url is None:
        # head_object 404'd: row exists but the bytes are gone.
        # Commit the audit (a denied-bytes attempt is still valuable
        # signal) before raising 410.
        db.commit()
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="storage_object_missing")

    expires_at = datetime.now(UTC) + timedelta(seconds=_DOWNLOAD_URL_TTL_SECONDS)
    return DossierDownloadResponse(download_url=download_url, expires_at=expires_at)


@router.get("/api/dossiers/{dossier_id}/pdf/stream")
def stream_dossier_pdf_endpoint(
    dossier_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
) -> StreamingResponse:
    """Stream dossier PDF bytes through the API (no client-facing S3 URL).

    Bypasses the S3 pre-signed URL flow so downloads work regardless of
    whether the S3 public endpoint is reachable from the browser (e.g. behind
    a university reverse proxy that only exposes the API path).
    """
    detail = get_dossier_detail(db, dossier_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="dossier_not_found")

    payload, owner_id, owner_team_id = detail
    user_role = user.role.value if hasattr(user.role, "value") else user.role
    if not can_view_dossier(
        requester_role=user_role,
        requester_id=user.id,
        requester_team_id=user.team_id,
        owner_id=owner_id,
        owner_team_id=owner_team_id,
    ):
        record_audit(
            db,
            action="dossier.access_denied",
            target_table="dossiers",
            target_id=dossier_id,
            user_id=user.id,
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
            details={"requester_role": user_role, "owner_id": owner_id},
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    dossier = db.get(Dossier, dossier_id)
    storage_path = dossier.storage_path if dossier is not None else None
    if not storage_path:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="storage_object_missing")

    record_audit(
        db,
        action="dossier.download",
        target_table="dossiers",
        target_id=dossier_id,
        user_id=user.id,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        details={"storage_path": storage_path, "sha256": dossier.sha256 if dossier else None},
    )
    db.commit()

    inquiry_number = (
        payload.get("inquiry_number") if isinstance(payload, dict) else getattr(payload, "inquiry_number", None)
    )
    safe_inquiry = (inquiry_number or "").replace("/", "-").replace("\\", "-").strip("-") or f"dossier-{dossier_id}"
    filename = f"dossie_{safe_inquiry}.pdf"

    try:
        s3_response = get_s3_client().get_object(Bucket=NOME_DO_BUCKET, Key=storage_path)
    except ClientError:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="storage_object_missing")

    return StreamingResponse(
        s3_response["Body"],
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.get("/api/dossiers/{search_id}/status", response_model=DossierStatusResponse)
def get_dossier_status_endpoint(
    search_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
) -> DossierStatusResponse:
    """Polling fallback. Always 200 while the search exists.

    Returns ``state="pending"`` between accept and worker flush so the
    client can keep polling without distinguishing 404-during-creation from
    404-search-missing. The search itself must exist (404 if not) so a
    typo'd id gets a clear error.

    On 403, writes a ``dossier.access_denied`` audit row (#155) so probes
    against the polling endpoint show up alongside the detail-endpoint
    rows. Same shape as :func:`get_dossier_detail_endpoint`.
    """
    search = db.get(Search, search_id)
    if search is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="search_not_found")

    user_role = user.role.value if hasattr(user.role, "value") else user.role
    creator_team_id: int | None = None
    if search.created_by is not None:
        creator = db.get(User, search.created_by)
        creator_team_id = creator.team_id if creator is not None else None
    if not can_view_dossier(
        requester_role=user_role,
        requester_id=user.id,
        requester_team_id=user.team_id,
        owner_id=search.created_by,
        owner_team_id=creator_team_id,
    ):
        record_audit(
            db,
            action="dossier.access_denied",
            target_table="dossiers",
            target_id=None,
            user_id=user.id,
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
            details={
                "requester_role": user_role,
                "owner_id": search.created_by,
                "endpoint": "GET /api/dossiers/{search_id}/status",
                "search_id": search_id,
            },
        )
        # See note in get_dossier_detail_endpoint — commit before raising
        # so the audit row survives the session rollback.
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    dossier = db.query(Dossier).filter(Dossier.search_id == search_id, Dossier.is_latest_version.is_(True)).first()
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
