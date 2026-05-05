"""FastAPI audit-log endpoints — issue #177.

Exposes the read side of ``audit_logs`` for the SUPERVISOR + ADMINISTRATOR
viewer page. The table is write-only at the DB layer (BEFORE
UPDATE/DELETE trigger from migration 0005, partitioned by month per
0006); the API enforces the same restriction by exposing **only** a
paginated list — no detail / mutation endpoints.

RBAC scope:

- ``SUPERVISOR`` — sees rows whose ``user_id`` belongs to a User with
  the requester's ``team_id`` (#163 semantics, mirroring the dossier
  list rule).
- ``ADMINISTRATOR`` — sees every row.
- ``INVESTIGATOR`` — 403 + ``audit.access_denied`` audit row written
  before the raise so a probe pattern shows up in the trail.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from database.models import User
from src.audit import list_audit_logs, record_audit
from src.audit.schemas import AuditLogItemResponse, AuditLogListResponse
from src.auth.dependencies import get_current_user, get_db

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["audit"])

_PRIVILEGED_ROLES: frozenset[str] = frozenset({"SUPERVISOR", "ADMINISTRATOR"})


@router.get("/api/audit-logs", response_model=AuditLogListResponse)
def list_audit_logs_endpoint(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    action: str | None = None,
    user_id: int | None = None,
    target_table: str | None = None,
    target_id: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> AuditLogListResponse:
    """Paginated audit-log read with role-scoped visibility (#177).

    Status codes:

    - **403** — caller is not SUPERVISOR / ADMINISTRATOR. Writes
      ``audit.access_denied`` with the request context before raising
      so the probe is captured (mirrors the dossier-detail pattern at
      ``src/dossier/router.py:261-279``). The commit is load-bearing —
      the HTTPException would otherwise roll the audit row back.
    - **200** — paginated envelope. Writes ``audit.viewed`` with the
      filter set in ``details`` so a misuse-investigation can replay
      who looked at what.
    """
    user_role = user.role.value if hasattr(user.role, "value") else user.role
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    if user_role not in _PRIVILEGED_ROLES:
        record_audit(
            db,
            action="audit.access_denied",
            target_table="audit_logs",
            target_id=None,
            user_id=user.id,
            ip=ip,
            user_agent=user_agent,
            details={
                "requester_role": user_role,
                "endpoint": "GET /api/audit-logs",
            },
        )
        # Commit BEFORE raising so the audit row survives the request's
        # session-rollback path (HTTPException triggers rollback).
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    items, total = list_audit_logs(
        db,
        requester_role=user_role,
        requester_team_id=user.team_id,
        page=page,
        page_size=page_size,
        action=action,
        user_id=user_id,
        target_table=target_table,
        target_id=target_id,
        date_from=date_from,
        date_to=date_to,
    )

    record_audit(
        db,
        action="audit.viewed",
        target_table="audit_logs",
        target_id=None,
        user_id=user.id,
        ip=ip,
        user_agent=user_agent,
        details={
            "requester_role": user_role,
            "page": page,
            "page_size": page_size,
            "filters": {
                "action": action,
                "user_id": user_id,
                "target_table": target_table,
                "target_id": target_id,
                "date_from": date_from.isoformat() if date_from else None,
                "date_to": date_to.isoformat() if date_to else None,
            },
            "total": total,
        },
    )
    db.commit()

    return AuditLogListResponse(
        items=[AuditLogItemResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )
