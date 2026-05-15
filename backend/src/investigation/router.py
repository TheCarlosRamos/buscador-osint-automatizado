"""FastAPI investigation endpoints — issue #216.

Currently exposes:

- ``GET /api/inquiries`` — paginated, RBAC-scoped inquiry list. Mirrors
  :func:`src.orchestration.router.list_searches_endpoint` exactly so the
  frontend list-page pattern stays uniform across resources.

The corresponding write endpoints (``POST /api/inquiries`` for admin
registration, ``PATCH /api/inquiries/{code}`` for status transitions)
are deferred to Option 2 of #214.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from database.models import User
from src.audit import record_audit
from src.auth.dependencies import get_db, require_role
from src.investigation import _INQUIRY_STATUSES, list_inqueritos
from src.investigation.schemas import InquiryListItemResponse, InquiryListResponse

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["investigation"])

_require_investigator = require_role("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR")


@router.get("/api/inquiries", response_model=InquiryListResponse)
def list_inquiries_endpoint(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(_require_investigator),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    sort_direction: Annotated[str, Query(pattern="^(asc|desc)$")] = "desc",
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    code: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
) -> InquiryListResponse:
    """Paginated inquiry list with role-scoped visibility (#216).

    Mirrors :func:`src.orchestration.router.list_searches_endpoint`.
    Writes an ``inquiries.list_viewed`` audit row with the active filter
    set so misuse patterns (e.g. someone repeatedly listing other teams)
    surface in the audit trail.
    """
    if status_filter is not None and status_filter not in _INQUIRY_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"invalid_status:{status_filter}",
        )

    user_role = user.role.value if hasattr(user.role, "value") else user.role
    items, total = list_inqueritos(
        db,
        requester_id=user.id,
        requester_role=user_role,
        requester_team_id=user.team_id,
        page=page,
        page_size=page_size,
        sort_direction=sort_direction,
        date_from=date_from,
        date_to=date_to,
        code=code,
        status_filter=status_filter,
    )

    record_audit(
        db,
        action="inquiries.list_viewed",
        target_table="inquiries",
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
                "code": code,
                "status": status_filter,
            },
            "total": total,
        },
    )
    db.commit()

    return InquiryListResponse(
        items=[InquiryListItemResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )
