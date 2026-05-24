"""Merge dossier versioning and audit hash-chain migration heads.

Revision ID: 0032_merge_dossier_audit_heads
Revises: 0031_add_version_number, 0030_audit_log_hash_chain
Create Date: 2026-05-13 00:00:00.000000
"""

from collections.abc import Sequence

revision: str = "0032_merge_dossier_audit_heads"
down_revision: str | Sequence[str] | None = ("0031_add_version_number", "0030_audit_log_hash_chain")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
