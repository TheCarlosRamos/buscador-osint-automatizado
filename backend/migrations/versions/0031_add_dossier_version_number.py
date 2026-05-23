"""Add version_number to dossier version history.

Revision ID: 0031_add_version_number
Revises: 0030_dossier_revision_versioning
Create Date: 2026-05-13 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031_add_version_number"
down_revision: str | Sequence[str] | None = "0030_dossier_revision_versioning"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("dossiers", sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"))
    op.alter_column(
        "dossiers", "status", existing_type=sa.String(length=16), type_=sa.String(length=24), nullable=False
    )
    op.alter_column("dossiers", "version_number", server_default=None)


def downgrade() -> None:
    op.alter_column(
        "dossiers", "status", existing_type=sa.String(length=24), type_=sa.String(length=16), nullable=False
    )
    op.drop_column("dossiers", "version_number")
