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
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import AuditLog, User
from src.audit.hash_chain import verify_hash_chain, verify_rows_with_anchors
from src.audit.schemas import (
    AuditLogItemResponse,
    AuditLogListResponse,
    VerifyHashChainRequest,
    VerifyHashChainResponse,
)
from src.audit.service import list_audit_logs, record_audit, resolve_chain_anchor_prev_hash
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


@router.post("/api/audit-logs/verify-chain", response_model=VerifyHashChainResponse)
def verify_hash_chain_endpoint(
    request: Request,
    body: VerifyHashChainRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> VerifyHashChainResponse:
    """Verify the integrity of the audit log hash chain (#183).

    Only SUPERVISOR and ADMINISTRATOR can call this endpoint. Verifies that
    all rows in the specified window form an unbroken SHA-256 chain where
    each row_hash = SHA-256(prev_hash || canonical_json(row)).

    Rows are ordered globally by ``(created_at, id)`` ascending. When
    ``date_from``, ``date_to``, or ``actor`` narrow the set, the first row may
    point to a predecessor **outside** the window; the verifier anchors the
    first link using that predecessor's ``row_hash`` (or the chain-start
    sentinel if the window begins at the table origin).

    Status codes:

    - **403** — caller is not SUPERVISOR / ADMINISTRATOR.
    - **200** — verification result (is_valid + message).

    Request body:

    - ``date_from`` — start of verification window (UTC, inclusive).
    - ``date_to`` — end of verification window (UTC, inclusive).
    - ``actor`` — optional filter to verify only rows with this actor.
    """
    user_role = user.role.value if hasattr(user.role, "value") else user.role
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    if user_role not in _PRIVILEGED_ROLES:
        record_audit(
            db,
            action="audit.verify_chain_denied",
            target_table="audit_logs",
            target_id=None,
            user_id=user.id,
            ip=ip,
            user_agent=user_agent,
            details={
                "requester_role": user_role,
                "endpoint": "POST /api/audit-logs/verify-chain",
            },
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    # Build query for the verification window
    query = select(AuditLog).order_by(AuditLog.created_at.asc(), AuditLog.id.asc())

    if body.date_from:
        query = query.where(AuditLog.created_at >= body.date_from)
    if body.date_to:
        query = query.where(AuditLog.created_at <= body.date_to)
    if body.actor:
        query = query.where(AuditLog.actor == body.actor)

    rows = db.execute(query).scalars().all()

    if body.actor:
        # An actor filter yields a sparse set: consecutive returned rows are
        # not adjacent in the global chain, so each row's stored prev_hash
        # points at a predecessor outside the window. Verify every row
        # against its own global-predecessor anchor instead of threading the
        # chain through the filtered rows (#338).
        anchors = [resolve_chain_anchor_prev_hash(db, row) for row in rows]
        is_valid, message = verify_rows_with_anchors(rows, anchors)
    else:
        anchor = resolve_chain_anchor_prev_hash(db, rows[0]) if rows else None
        is_valid, message = verify_hash_chain(rows, initial_prev_hash=anchor)

    # Log the verification attempt
    record_audit(
        db,
        action="audit.chain_verified",
        target_table="audit_logs",
        target_id=None,
        user_id=user.id,
        ip=ip,
        user_agent=user_agent,
        details={
            "requester_role": user_role,
            "date_from": body.date_from.isoformat() if body.date_from else None,
            "date_to": body.date_to.isoformat() if body.date_to else None,
            "actor_filter": body.actor,
            "rows_verified": len(rows),
            "is_valid": is_valid,
        },
    )
    db.commit()

    tampering_details = None
    if not is_valid and "expected" in message:
        # Extract first mismatch info for the response
        tampering_details = message

    return VerifyHashChainResponse(
        is_valid=is_valid,
        message=message,
        rows_verified=len(rows),
        tampering_details=tampering_details,
    )
