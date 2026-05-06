"""search_criteria table — normalised search-criteria rows

Issue #106. Adds the CRITERIO_BUSCA table from
``documentation/database/MODELAGEM_BANCO_DADOS.md`` so a ``Search`` can carry
multiple structured criteria (CPF / email / phone / name / ...) instead of
the legacy free-text ``searches.query`` column.

Column-name mapping vs. the modelling document:

    CRITERIO_BUSCA -> search_criteria
      idCriterio    -> id
      idBusca       -> search_id        (FK searches.id)
      tipoCriterio  -> criterion_type
      valorCriterio -> criterion_value

The api_worker GRANT profile is full CRUD: criteria can be added, edited,
or removed while a search is being authored, and operators may revise an
inquiry's criteria after creation. Issue #26's permission matrix
(migration 0008) explicitly defers per-table GRANTs for #105–#109 to each
follow-up migration; this is the #106 contribution.

Revision ID: 0010_search_criteria
Revises: 0009_audit_logs_evidence_fk
Create Date: 2026-05-02 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_search_criteria"
down_revision: str | Sequence[str] | None = "0009_audit_logs_evidence_fk"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ensure_role_exists() -> None:
    """Mirror of the helper in 0008 — see that migration for rationale."""
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'api_worker') THEN
                CREATE ROLE api_worker LOGIN PASSWORD 'placeholder-set-by-init-roles-sh';
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    op.create_table(
        "search_criteria",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("search_id", sa.Integer(), sa.ForeignKey("searches.id"), nullable=False),
        sa.Column("criterion_type", sa.String(length=32), nullable=False),
        sa.Column("criterion_value", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_search_criteria_search_id", "search_criteria", ["search_id"])

    _ensure_role_exists()
    op.execute("REVOKE ALL ON TABLE search_criteria FROM api_worker")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE search_criteria TO api_worker")


def downgrade() -> None:
    op.execute("REVOKE ALL ON TABLE search_criteria FROM api_worker")
    op.drop_index("ix_search_criteria_search_id", table_name="search_criteria")
    op.drop_table("search_criteria")
