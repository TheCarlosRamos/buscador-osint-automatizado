"""FastAPI scrapers-health endpoints — issue #179.

Exposes ``GET /api/scrapers/health`` for the ADMINISTRATOR dashboard.
RBAC is the same audit-on-deny pattern used by ``src/audit/router.py``
and the admin-users endpoint: the role check is inlined so the denial
audit row gets written + committed before the 403 raise (which would
otherwise roll the row back).
"""

from __future__ import annotations

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from database.models import User
from src.audit import record_audit
from src.auth.dependencies import get_current_user, get_db
from src.scrapers.schemas import ScraperHealthItemResponse, ScraperHealthListResponse
from src.scrapers.service import list_scraper_health

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["scrapers"])


@router.get("/api/scrapers/health", response_model=ScraperHealthListResponse)
def list_scraper_health_endpoint(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ScraperHealthListResponse:
    """Per-source health snapshot for the ADMIN dashboard (#179).

    Status codes:

    - **403** — caller is not ``ADMINISTRATOR``. Writes
      ``scrapers.health.access_denied`` before raising so the probe is
      captured. The commit is load-bearing — see the audit router for
      the full rationale.
    - **200** — list of ``ScraperHealthItemResponse``. Writes
      ``scrapers.health.viewed`` on success.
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
            },
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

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

    return ScraperHealthListResponse(
        items=[ScraperHealthItemResponse.model_validate(item) for item in items],
    )
