"""collection_results table — promoted, durable scrape results

Issue #107. Adds the RESULTADO_COLETA table from
``documentation/database/MODELAGEM_BANCO_DADOS.md`` — the durable counterpart
of ``temporary_collection_results`` (RESULTADO_COLETA_TEMPORARIA). Once a
temporary scrape passes ETL it is moved here for permanent retention,
alongside the ``evidences`` table that holds the binary anchor.

Column-name mapping vs. the modelling document:

    RESULTADO_COLETA -> collection_results
      idResultado     -> id
      idBusca         -> search_id        (FK searches.id)
      idFonte         -> source_id        (FK sources.id deferred to #105)
      status          -> status
      dadosBrutosJSON -> raw_data
      tamanhoBytes    -> size_bytes
      hashConteudo    -> content_hash
      tentativas      -> attempts
      ultimoErro      -> last_error
      coletadoEm      -> collected_at

The api_worker GRANT profile is INSERT + SELECT only — promoted results are
part of the chain-of-custody trail (analogous to ``evidences``) and the
issue body explicitly excludes this table from #79 pruning. Issue #26's
permission matrix (migration 0008) defers per-table GRANTs for #105–#109
to each follow-up migration; this is the #107 contribution.

The ``source_id`` column has NO ``ForeignKey`` constraint because the
``sources`` (FONTE) table is owned by issue #105 in the
``epic:web-crawlers`` group. The column is indexed and nullable, mirroring
the precedent set by ``temporary_collection_results.source_id``. A future
migration will add the FK once #105 lands.

Revision ID: 0011_collection_results
Revises: 0010_search_criteria
Create Date: 2026-05-02 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_collection_results"
down_revision: str | Sequence[str] | None = "0010_search_criteria"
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
        "collection_results",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("search_id", sa.Integer(), sa.ForeignKey("searches.id"), nullable=False),
        # FK to sources.id deferred to #105 — see module docstring.
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("raw_data", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_collection_results_search_id", "collection_results", ["search_id"])
    op.create_index("ix_collection_results_source_id", "collection_results", ["source_id"])

    _ensure_role_exists()
    op.execute("REVOKE ALL ON TABLE collection_results FROM api_worker")
    op.execute("GRANT SELECT, INSERT ON TABLE collection_results TO api_worker")


def downgrade() -> None:
    op.execute("REVOKE ALL ON TABLE collection_results FROM api_worker")
    op.drop_index("ix_collection_results_source_id", table_name="collection_results")
    op.drop_index("ix_collection_results_search_id", table_name="collection_results")
    op.drop_table("collection_results")
