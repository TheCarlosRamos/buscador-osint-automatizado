"""FastAPI orchestration endpoint — issue #21.

Exposes ``POST /api/searches`` as the API entry point that maps to
:func:`src.orchestration.service.start_search`.

Status / results endpoints land in PR 4 of #21; the polling fallback
(``GET /api/searches/{id}/status``) already exists in
:mod:`src.events.router`.
"""

from __future__ import annotations

import os

import redis as redis_lib
import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from database.models import User
from src.auth.dependencies import get_db, require_role
from src.core.config import RedisSettings
from src.orchestration.rate_limiter import (
    DEFAULT_MAX_CONCURRENT_INVESTIGATOR,
    ConcurrencyRateLimiter,
    RateLimitExceeded,
)
from src.orchestration.schemas import CreateSearchRequest, SearchAcceptedResponse
from src.orchestration.service import (
    InvalidCPFError,
    InvalidInquiryNumberError,
    UnknownInquiryError,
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

    In production this is :func:`src.queue.etl_tasks.run_pipeline`.
    Tests override this dep with a recording stub to avoid Celery.
    Returns ``None`` if the env var ``ORCHESTRATION_DISPATCH_DISABLED``
    is set (smoke tests).
    """
    if os.environ.get("ORCHESTRATION_DISPATCH_DISABLED") == "1":
        return None
    from src.queue.etl_tasks import run_pipeline  # noqa: PLC0415

    return run_pipeline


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
    - **404** — inquiry-number is well-formed but no inquiry matches
    - **429** — rate-limit cap exceeded
    - **401 / 403** — auth / role gate
    - **202** — accepted, dispatch in progress
    """
    # Pre-validate inquiry-number outside ``start_search`` so we can
    # convert it to 422 before hitting the rate limiter (don't punish
    # a user with a slot for a request that was never going to land).
    try:
        validate_inquiry_number(payload.inquiry_number)
    except InvalidInquiryNumberError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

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
    except (InvalidCPFError, InvalidInquiryNumberError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except UnknownInquiryError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except RateLimitExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc

    return SearchAcceptedResponse(
        search_id=search_id,
        status_url=f"/api/searches/{search_id}/status",
        stream_url=f"/api/events/stream?search_id={search_id}",
        in_flight=in_flight if in_flight else None,
    )
