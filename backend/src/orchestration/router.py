"""FastAPI orchestration endpoints — issue #21.

Exposes the writer + reader sides of the search lifecycle:

- ``POST /api/searches`` — start a new search (PR 3).
- ``GET /api/searches/{id}/status`` — per-worker breakdown + audit
  trail (PR 4). Replaces the bare-bones polling fallback that
  :mod:`src.events.router` shipped in PR 1.
- ``GET /api/searches/{id}/results`` — aggregated results when the
  search has completed (or partially completed). Returns 409 while
  the orchestration pipeline is still running.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

import redis as redis_lib
import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from database.models import Search, User
from src.audit import record_audit
from src.auth.dependencies import get_db, require_role
from src.core.config import RedisSettings
from src.orchestration.rate_limiter import (
    DEFAULT_MAX_CONCURRENT_INVESTIGATOR,
    ConcurrencyRateLimiter,
    RateLimitExceeded,
)
from src.orchestration.schemas import (
    CreateSearchRequest,
    SearchAcceptedResponse,
    SearchListItemResponse,
    SearchListResponse,
)
from src.orchestration.service import (
    _VALID_SEARCH_STATUS_FILTERS,  # noqa: PLC2701
    InvalidCPFError,
    InvalidInquiryNumberError,
    ResultsNotReadyError,
    UnknownSearchError,
    get_search_results,
    get_search_status,
    list_searches,
    start_search,
)
from src.orchestration.validators import validate_inquiry_number

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["orchestration"])

_require_investigator = require_role("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR")


def _resolve_redis_client() -> redis_lib.Redis:
    """Build the Redis client the rate limiter uses.

    Reads the same ``REDIS_*`` env vars the rest of the stack uses.
    Imported lazily so unit tests that override the dependency don't
    pay the connection cost.
    """
    settings = RedisSettings()
    return redis_lib.from_url(settings.url, decode_responses=True)


def get_rate_limiter() -> ConcurrencyRateLimiter:
    """FastAPI dependency: build a rate limiter backed by Redis."""
    return ConcurrencyRateLimiter(
        client=_resolve_redis_client(),
        max_concurrent=DEFAULT_MAX_CONCURRENT_INVESTIGATOR,
    )


def get_dispatcher() -> object | None:
    """FastAPI dependency: resolve the Celery dispatcher.

    Returns ``None`` so :func:`src.orchestration.service._fan_out_to_scrapers`
    runs in production. Tests inject a recording stub via
    ``app.dependency_overrides[get_dispatcher]`` when they need the legacy
    single-payload path. See #256 for the prior inverted default.
    """
    return None


@router.post(
    "/api/searches",
    response_model=SearchAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_search_endpoint(
    request: Request,
    payload: CreateSearchRequest,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
    rate_limiter: ConcurrencyRateLimiter = Depends(get_rate_limiter),
    dispatcher: object | None = Depends(get_dispatcher),
) -> SearchAcceptedResponse:
    """Validate, audit, dispatch a new search.

    Returns 202 + the new ``search_id`` and the URLs the client should
    use to follow the lifecycle (SSE preferred, polling fallback).

    Status codes:

    - **422** — invalid CPF or invalid inquiry-number format
    - **429** — rate-limit cap exceeded
    - **401 / 403** — auth / role gate
    - **202** — accepted, dispatch in progress (the inquiry row is
      created on first reference per #214 — no 404 path)
    """
    # Pre-validate inquiry-number outside ``start_search`` so we can
    # convert it to 422 before hitting the rate limiter (don't punish
    # a user with a slot for a request that was never going to land).
    try:
        validate_inquiry_number(payload.inquiry_number)
    except InvalidInquiryNumberError as exc:
        # Return a stable, machine-readable code (#374) so the client can
        # map it to a specific message instead of a generic failure. The
        # human-readable English text stays in ``exc`` for the audit/log.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="invalid_inquiry_number"
        ) from exc

    publisher = getattr(request.app.state, "kafka_publisher", None)
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    try:
        search_id, in_flight = start_search(
            db,
            user=user,
            cpf=payload.cpf,
            inquiry_number=payload.inquiry_number,
            criterios=[c.model_dump() for c in payload.criterios],
            rate_limiter=rate_limiter,
            publisher=publisher,
            ip=ip,
            user_agent=user_agent,
            dispatcher=dispatcher,
        )
    except InvalidCPFError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="invalid_cpf"
        ) from exc
    except InvalidInquiryNumberError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="invalid_inquiry_number"
        ) from exc
    except RateLimitExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="rate_limit_exceeded",
        ) from exc

    return SearchAcceptedResponse(
        search_id=search_id,
        status_url=f"/api/searches/{search_id}/status",
        stream_url=f"/api/events/stream?search_id={search_id}",
        in_flight=in_flight if in_flight else None,
    )


@router.get("/api/searches", response_model=SearchListResponse)
def list_searches_endpoint(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    sort_direction: Annotated[str, Query(pattern="^(asc|desc)$")] = "desc",
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    inquiry_number: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
) -> SearchListResponse:
    """Paginated search list with role-scoped visibility (#176).

    Mirrors :func:`src.dossier.router.list_dossiers_endpoint`. The
    INVESTIGATOR / SUPERVISOR / ADMINISTRATOR scope rule is implemented
    by :func:`src.orchestration.service.list_searches` so the WHERE
    clause is the single source of truth — no per-row check needed.
    Writes a ``searches.list_viewed`` audit row with the active filter
    set so a misuse pattern (e.g. someone repeatedly listing other
    teams) shows up in the audit trail.
    """
    if status_filter is not None and status_filter not in _VALID_SEARCH_STATUS_FILTERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"invalid_status:{status_filter}",
        )

    user_role = user.role.value if hasattr(user.role, "value") else user.role
    items, total = list_searches(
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
        status_filter=status_filter,
    )

    record_audit(
        db,
        action="searches.list_viewed",
        target_table="searches",
        target_id=None,
        user_id=user.id,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        details={
            "requester_role": user_role,
            "page": page,
            "page_size": page_size,
            "filters": {
                "date_from": date_from.isoformat() if date_from else None,
                "date_to": date_to.isoformat() if date_to else None,
                "inquiry_number": inquiry_number,
                "status": status_filter,
            },
            "total": total,
        },
    )
    db.commit()

    return SearchListResponse(
        items=[SearchListItemResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


_PRIVILEGED_ROLES: frozenset[str] = frozenset({"SUPERVISOR", "ADMINISTRATOR"})


def _check_read_rbac(search, user: User) -> None:
    """Apply the same RBAC the SSE stream uses: creator OR supervisor+.

    Returning the same 403 for both "not yours" and "you don't have the
    role" avoids leaking the existence of a search the caller can't
    see.
    """
    user_role = user.role.value if hasattr(user.role, "value") else user.role
    if search.created_by != user.id and user_role not in _PRIVILEGED_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")


@router.get("/api/searches/{search_id}/status")
def get_search_status_endpoint(
    search_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
) -> dict[str, object]:
    """Aggregated orchestrator view: ``Search.status`` + per-worker
    breakdown (Redis-backed) + last 50 audit-trail entries.

    Always 200 while the search exists — the client polls. The endpoint
    is the SSE fallback path; real-time consumers prefer
    ``GET /api/events/stream``.
    """
    redis_client = _resolve_redis_client()
    try:
        result = get_search_status(db, search_id, redis_client=redis_client)
    except UnknownSearchError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    # RBAC after the lookup so we have a Search row to check ownership.
    search_view: dict[str, object] = result
    search_row = db.get(Search, search_id)
    if search_row is not None:
        _check_read_rbac(search_row, user)
    return search_view


@router.get("/api/searches/{search_id}/results")
def get_search_results_endpoint(
    search_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
) -> dict[str, object]:
    """Aggregated dossier-ready data when the search is complete or
    partially complete.

    Returns 409 while the search is still ``running`` / ``dispatched``
    so the client knows to keep polling.
    """
    search_row = db.get(Search, search_id)
    if search_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="search_not_found")
    _check_read_rbac(search_row, user)

    try:
        return get_search_results(db, search_id, redis_client=_resolve_redis_client())
    except UnknownSearchError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResultsNotReadyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
