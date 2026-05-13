"""Add hash chain columns to audit_logs for integrity verification.

Issue #183 / PR closes #177. Adds `prev_hash` and `row_hash` columns to
enable external verification of audit log integrity without trusting the
database trigger to have always been in place.

The hash chain is computed as:

    row_hash = SHA-256(prev_hash || canonical_json(row_data))

where canonical_json serializes the row deterministically (sorted keys,
no extra whitespace). The first row in the chain after this migration
will have prev_hash set to a sentinel value (the SHA-256 of 'CHAIN_START').

Revision ID: 0030_audit_log_hash_chain
Revises: 0029_api_worker_grants_completeness
Create Date: 2026-05-12 00:00:00.000000

"""

import hashlib
import json
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0030_audit_log_hash_chain"
down_revision: str | Sequence[str] | None = "0029_api_worker_grants_completeness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Sentinel value for the first hash in the chain (after migration)
CHAIN_START_SENTINEL = hashlib.sha256(b"CHAIN_START").hexdigest()


def _compute_row_hash(prev_hash: str, row_data: dict) -> str:
    """Compute SHA-256(prev_hash || canonical_json(row_data))."""
    canonical_json = json.dumps(row_data, separators=(",", ":"), sort_keys=True)
    combined = (prev_hash + canonical_json).encode("utf-8")
    return hashlib.sha256(combined).hexdigest()


def _serialize_audit_row(row: dict) -> dict:
    """Extract hashable fields from an audit row.

    Excludes prev_hash and row_hash from the serialization so they are
    not part of the hash computation. Preserves insertion order by
    extracting in a predictable order (alphabetically sorted by column name).
    """
    hashable_fields = {
        k: v
        for k, v in sorted(row.items())
        if k not in ("id", "prev_hash", "row_hash") and v is not None
    }
    # Convert datetime objects to ISO format strings for JSON serialization
    for k, v in hashable_fields.items():
        if hasattr(v, "isoformat"):
            hashable_fields[k] = v.isoformat()
    return hashable_fields


def upgrade() -> None:
    """Add prev_hash and row_hash columns, populate with chain data."""
    # Add columns (nullable initially for the backfill)
    op.add_column("audit_logs", sa.Column("prev_hash", sa.String(length=64), nullable=True))
    op.add_column("audit_logs", sa.Column("row_hash", sa.String(length=64), nullable=True))

    # Enable writes temporarily for the backfill
    op.execute("SET LOCAL audit_log.allow_writes = 'on'")

    # Get connection and fetch all rows in order
    connection = op.get_bind()

    # Query all rows ordered by (created_at, id) to ensure deterministic order
    rows = connection.execute(
        sa.text("""
            SELECT
                id, search_id, actor, action, entity_type, entity_id,
                evidence_id, user_id, target_table, source_ip, user_agent,
                payload, created_at
            FROM audit_logs
            ORDER BY created_at ASC, id ASC
        """)
    ).fetchall()

    # Compute hashes and update rows
    prev_hash = CHAIN_START_SENTINEL
    for row in rows:
        row_dict = dict(row._mapping)
        row_data = _serialize_audit_row(row_dict)
        current_hash = _compute_row_hash(prev_hash, row_data)

        connection.execute(
            sa.text("""
                UPDATE audit_logs
                SET prev_hash = :prev_hash, row_hash = :row_hash
                WHERE id = :id
            """),
            {
                "prev_hash": prev_hash,
                "row_hash": current_hash,
                "id": row_dict["id"],
            },
        )

        prev_hash = current_hash

    # Make columns NOT NULL
    op.alter_column(
        "audit_logs",
        "prev_hash",
        existing_type="VARCHAR(64)",
        nullable=False,
    )
    op.alter_column(
        "audit_logs",
        "row_hash",
        existing_type="VARCHAR(64)",
        nullable=False,
    )

    # Create indexes for efficient chain verification queries
    op.create_index("ix_audit_logs_prev_hash", "audit_logs", ["prev_hash"])
    op.create_index("ix_audit_logs_row_hash", "audit_logs", ["row_hash"])


def downgrade() -> None:
    """Remove hash chain columns."""
    op.drop_index("ix_audit_logs_row_hash", "audit_logs")
    op.drop_index("ix_audit_logs_prev_hash", "audit_logs")
    op.drop_column("audit_logs", "row_hash")
    op.drop_column("audit_logs", "prev_hash")
