"""FastAPI scrapers-health endpoints — issues #179, #189.

Exposes ``GET /api/scrapers/health`` for the ADMINISTRATOR dashboard.
RBAC is the same audit-on-deny pattern used by ``src/audit/router.py``
and the admin-users endpoint: the role check is inlined so the denial
audit row gets written + committed before the 403 raise (which would
otherwise roll the row back).

The route serves two response shapes from one path, picked by ``?history=true``:

- ``?history=false`` (default) — ``ScraperHealthListResponse`` snapshot.
- ``?history=true&source=<name>&page=<n>&page_size=<n>`` —
  ``ScraperHealthHistoryListResponse`` paginated samples for one source
  (#189). The ``?history=true`` flag is inherited from the original spec
  in #179; a separate sub-path would be cleaner FastAPI ergonomics but
  would break the contract the issue still references.
"""

from __future__ import annotations

import os
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from database.models import User
from src.audit import record_audit
from src.auth.dependencies import get_current_user, get_db
from src.scrapers.schemas import (
    ScraperHealthHistoryItemResponse,
    ScraperHealthHistoryListResponse,
    ScraperHealthItemResponse,
    ScraperHealthListResponse,
)
from src.scrapers.service import (
    SourceNotFoundError,
    list_scraper_health,
    list_scraper_health_history,
)

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["scrapers"])


def _anonymity_status() -> tuple[bool, bool]:
    """Best-effort egress-anonymity status for the health dashboard (#337).

    Returns ``(anonymity_required, proxy_pool_configured)`` read from the
    backend's environment. ``proxy_pool_configured`` is inferred from
    ``PROXY_POOL_URLS``; the Vault-backed pool used by the workers is not
    visible from the backend process, so a Vault-only deployment may report
    ``False`` here — the flag is a warning aid, not an authoritative probe.
    """
    anonymity_required = os.environ.get("ANONYMITY_REQUIRED", "").strip().lower() == "true"
    proxy_pool_configured = bool(os.environ.get("PROXY_POOL_URLS", "").strip())
    return anonymity_required, proxy_pool_configured


@router.get(
    "/api/scrapers/health",
    response_model=ScraperHealthListResponse | ScraperHealthHistoryListResponse,
)
def list_scraper_health_endpoint(
    request: Request,
    history: Annotated[bool, Query()] = False,
    source: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ScraperHealthListResponse | ScraperHealthHistoryListResponse:
    """Per-source health for the ADMIN dashboard (#179, history added in #189).

    Status codes:

    - **403** — caller is not ``ADMINISTRATOR``. Writes
      ``scrapers.health.access_denied`` before raising so the probe is
      captured. The commit is load-bearing — see the audit router for
      the full rationale.
    - **400** — ``history=true`` without ``source`` (the history path is
      always per-source; without it the read would be unbounded).
    - **404** — ``history=true`` with a ``source`` that doesn't exist.
      Writes ``scrapers.health.history.viewed`` is *not* emitted in this
      case; the 403 path's denial-audit semantics don't extend to
      legitimate-but-empty queries.
    - **200** snapshot — list of ``ScraperHealthItemResponse``. Writes
      ``scrapers.health.viewed`` on success.
    - **200** history — paginated ``ScraperHealthHistoryItemResponse``.
      Writes ``scrapers.health.history.viewed`` with ``source`` + ``page``
      in the audit ``details``.
    """
    user_role = user.role.value if hasattr(user.role, "value") else user.role
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    if user_role != "ADMINISTRATOR":
        record_audit(
            db,
            action="scrapers.health.access_denied",
            target_table="sources",
            target_id=None,
            user_id=user.id,
            ip=ip,
            user_agent=user_agent,
            details={
                "requester_role": user_role,
                "endpoint": "GET /api/scrapers/health",
                "history": history,
            },
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    if history:
        if source is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="source_required_for_history",
            )
        try:
            items, total = list_scraper_health_history(
                db,
                source_name=source,
                page=page,
                page_size=page_size,
            )
        except SourceNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="source_not_found",
            ) from exc

        record_audit(
            db,
            action="scrapers.health.history.viewed",
            target_table="scraper_health_history",
            target_id=None,
            user_id=user.id,
            ip=ip,
            user_agent=user_agent,
            details={
                "source": source,
                "page": page,
                "page_size": page_size,
                "count": len(items),
                "total": total,
            },
        )
        db.commit()

        return ScraperHealthHistoryListResponse(
            items=[ScraperHealthHistoryItemResponse.model_validate(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
            source=source,
        )

    items = list_scraper_health(db)

    record_audit(
        db,
        action="scrapers.health.viewed",
        target_table="sources",
        target_id=None,
        user_id=user.id,
        ip=ip,
        user_agent=user_agent,
        details={"count": len(items)},
    )
    db.commit()

    anonymity_required, proxy_pool_configured = _anonymity_status()
    return ScraperHealthListResponse(
        items=[ScraperHealthItemResponse.model_validate(item) for item in items],
        anonymity_required=anonymity_required,
        proxy_pool_configured=proxy_pool_configured,
    )
