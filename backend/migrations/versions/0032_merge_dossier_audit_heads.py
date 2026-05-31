"""Compatibility marker for the former dossier/audit Alembic merge.

Some development databases already stamped this revision while the
dossier-versioning and audit hash-chain branches were being merged. The
current migration history is linear, but Alembic must still be able to
locate this revision id before applying newer migrations.

Revision ID: 0032_merge_dossier_audit_heads
Revises: 0032_audit_log_hash_chain
Create Date: 2026-05-13 00:00:00.000000
"""

from collections.abc import Sequence

revision: str = "0032_merge_dossier_audit_heads"
down_revision: str | Sequence[str] | None = "0032_audit_log_hash_chain"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """No-op compatibility revision."""


def downgrade() -> None:
    """No-op compatibility revision."""
