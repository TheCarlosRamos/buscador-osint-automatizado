"""Evolve dossiers from 1:1 search mapping into a version chain.

Issue #243 requires dossier revision requests to create a new pending
version while preserving the old FINAL row for chain-of-custody
purposes. This migration:

- drops the global UNIQUE on ``dossiers.search_id``
- adds ``parent_dossier_id`` for the revision chain
- adds ``is_latest_version`` so reads can still resolve one active row
- adds ``revision_metadata`` for exclusion lists / justification context
- recreates the uniqueness rule as "one latest dossier per search"

Revision ID: 0030_dossier_revision_versioning
Revises: 0029_api_worker_grants_completeness
Create Date: 2026-05-10 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030_dossier_revision_versioning"
down_revision: str | Sequence[str] | None = "0029_api_worker_grants_completeness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("dossiers", sa.Column("parent_dossier_id", sa.Integer(), nullable=True))
    op.add_column(
        "dossiers",
        sa.Column("is_latest_version", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "dossiers",
        sa.Column("revision_metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_foreign_key(
        "fk_dossiers_parent_dossier_id_dossiers",
        "dossiers",
        "dossiers",
        ["parent_dossier_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.execute(
        """
        DO $$
        DECLARE constraint_name text;
        BEGIN
            SELECT con.conname
              INTO constraint_name
              FROM pg_constraint AS con
              JOIN pg_class AS rel
                ON rel.oid = con.conrelid
              JOIN pg_attribute AS attr
                ON attr.attrelid = rel.oid
               AND attr.attnum = ANY (con.conkey)
             WHERE rel.relname = 'dossiers'
               AND con.contype = 'u'
               AND attr.attname = 'search_id'
             LIMIT 1;

            IF constraint_name IS NOT NULL THEN
                EXECUTE format('ALTER TABLE dossiers DROP CONSTRAINT %I', constraint_name);
            END IF;
        END
        $$;
        """
    )

    op.create_index("ix_dossiers_search_id", "dossiers", ["search_id"])
    op.create_index("ix_dossiers_parent_dossier_id", "dossiers", ["parent_dossier_id"])
    op.create_index(
        "uq_dossiers_latest_per_search",
        "dossiers",
        ["search_id"],
        unique=True,
        postgresql_where=sa.text("is_latest_version = true"),
    )

    op.alter_column("dossiers", "is_latest_version", server_default=None)
    op.alter_column("dossiers", "revision_metadata", server_default=None)


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                  FROM dossiers
                 GROUP BY search_id
                HAVING COUNT(*) > 1
            ) THEN
                RAISE EXCEPTION 'cannot downgrade dossier versioning while searches have multiple dossier versions';
            END IF;
        END
        $$;
        """
    )

    op.drop_index("uq_dossiers_latest_per_search", table_name="dossiers")
    op.drop_index("ix_dossiers_parent_dossier_id", table_name="dossiers")
    op.drop_index("ix_dossiers_search_id", table_name="dossiers")
    op.drop_constraint("fk_dossiers_parent_dossier_id_dossiers", "dossiers", type_="foreignkey")
    op.drop_column("dossiers", "revision_metadata")
    op.drop_column("dossiers", "is_latest_version")
    op.drop_column("dossiers", "parent_dossier_id")
    op.create_unique_constraint("dossiers_search_id_key", "dossiers", ["search_id"])
