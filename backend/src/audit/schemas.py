"""Pydantic schemas for the audit-trail HTTP layer (issue #177)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AuditLogItemResponse(BaseModel):
    """One row in the paginated ``GET /api/audit-logs`` envelope.

    The ``audit_logs`` table is partitioned + write-only by trigger
    (migrations 0005 / 0006), so each row surfaced here is structurally
    immutable. The frontend renders an "imutável" badge from the row's
    presence alone — there is no per-row HMAC chain (that's a separate
    hardening follow-up).
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    actor: str
    action: str
    user_id: int | None = None
    user_name: str | None = Field(
        default=None,
        description=(
            "Resolved name for ``user_id`` so the table doesn't need a "
            "second round-trip per row. ``None`` when the row is "
            "system-emitted (``actor='system:...'``) or the user was "
            "purged out of band (audit row outlives the user)."
        ),
    )
    target_table: str | None = Field(
        default=None,
        description="``AuditLog.entity_type`` — kept under its plain name in the API.",
    )
    target_id: str | None = Field(
        default=None,
        description="``AuditLog.entity_id`` (string for cross-type compatibility).",
    )
    source_ip: str | None = None
    user_agent: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class AuditLogListResponse(BaseModel):
    """Paginated envelope for ``GET /api/audit-logs``. Mirrors the
    dossier list envelope so the frontend's mapping helpers stay
    uniform across resource lists."""

    items: list[AuditLogItemResponse]
    total: int
    page: int
    page_size: int
