"""Pydantic schemas for the audit-trail HTTP layer (issue #177)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AuditLogItemResponse(BaseModel):
    """One row in the paginated ``GET /api/audit-logs`` envelope.

    The ``audit_logs`` table is partitioned + write-only by trigger
    (migrations 0005 / 0006), so each row surfaced here is structurally
    immutable.     The ``row_hash`` and ``prev_hash`` fields (added by
    migration 0030) enable external verification of chain integrity via
    ``POST /api/audit-logs/verify-chain`` (global / windowed check), not
    implied by a single list row alone.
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
    row_hash: str = Field(
        description="SHA-256 hash of (prev_hash || canonical_json(row)) for integrity verification."
    )
    prev_hash: str = Field(
        description="SHA-256 hash of the previous row in the chain (or CHAIN_START sentinel for first row)."
    )


class AuditLogListResponse(BaseModel):
    """Paginated envelope for ``GET /api/audit-logs``. Mirrors the
    dossier list envelope so the frontend's mapping helpers stay
    uniform across resource lists."""

    items: list[AuditLogItemResponse]
    total: int
    page: int
    page_size: int


class VerifyHashChainRequest(BaseModel):
    """Request body for POST /api/audit-logs/verify-chain (#183)."""

    date_from: datetime | None = Field(
        default=None,
        description=(
            "Start of verification window (inclusive, UTC). The first returned row is "
            "anchored to its global predecessor so the chain remains verifiable when "
            "this date omits earlier history."
        ),
    )
    date_to: datetime | None = Field(
        default=None,
        description=(
            "End of verification window (inclusive, UTC). Ordering is always global "
            "(created_at, id ascending) within the window."
        ),
    )
    actor: str | None = Field(
        default=None,
        description=(
            "Optional filter: only rows whose ``actor`` matches are verified, still "
            "ordered globally; the first row is anchored to its predecessor in the "
            "full table (which may have a different actor)."
        ),
    )


class VerifyHashChainResponse(BaseModel):
    """Response for POST /api/audit-logs/verify-chain (#183)."""

    is_valid: bool = Field(
        description="True if all hashes in the chain verified, False if tampering detected."
    )
    message: str = Field(description="Human-readable result message.")
    rows_verified: int = Field(description="Number of rows in the verification window.")
    tampering_details: str | None = Field(
        default=None,
        description=(
            "If is_valid=False, describes the first mismatch found "
            "(row id, expected hash, actual hash)."
        ),
    )
