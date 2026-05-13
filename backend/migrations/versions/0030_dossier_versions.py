"""dossier revisions and 1:N search relationship

Revision ID: 0030_dossier_versions
Revises: 0029_api_worker_grants_completeness
Create Date: 2026-05-13 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0030_dossier_versions"
down_revision: str | Sequence[str] | None = "0029_api_worker_grants_completeness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("dossiers") as batch:
        batch.drop_constraint("dossiers_search_id_key", type_="unique")
        batch.alter_column("status", existing_type=sa.String(length=16), type_=sa.String(length=24), nullable=False)
        batch.add_column(sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"))
        batch.add_column(sa.Column("is_latest_version", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch.add_column(sa.Column("supersedes_dossier_id", sa.Integer(), nullable=True))
        batch.add_column(
            sa.Column(
                "revision_metadata",
                sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )
        batch.create_foreign_key(
            "fk_dossiers_supersedes_dossier_id",
            "dossiers",
            ["supersedes_dossier_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_dossiers_search_id", ["search_id"])
        batch.create_index("ix_dossiers_is_latest_version", ["is_latest_version"])
        batch.create_index("ix_dossiers_supersedes_dossier_id", ["supersedes_dossier_id"])
    op.create_index(
        "uq_dossiers_latest_per_search",
        "dossiers",
        ["search_id"],
        unique=True,
        postgresql_where=sa.text("is_latest_version IS TRUE"),
    )


def downgrade() -> None:
    op.drop_index("uq_dossiers_latest_per_search", table_name="dossiers")
    with op.batch_alter_table("dossiers") as batch:
        batch.drop_index("ix_dossiers_supersedes_dossier_id")
        batch.drop_index("ix_dossiers_is_latest_version")
        batch.drop_index("ix_dossiers_search_id")
        batch.drop_constraint("fk_dossiers_supersedes_dossier_id", type_="foreignkey")
        batch.drop_column("revision_metadata")
        batch.drop_column("supersedes_dossier_id")
        batch.drop_column("is_latest_version")
        batch.drop_column("version_number")
        batch.alter_column("status", existing_type=sa.String(length=24), type_=sa.String(length=16), nullable=False)
        batch.create_unique_constraint("dossiers_search_id_key", ["search_id"])
