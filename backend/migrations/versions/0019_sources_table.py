"""sources table — scraper / API catalogue with health telemetry

Issues #90 + #105 (the FONTE table itself was deferred from #26-D and is now
landing alongside the monitoring service that consumes it). Resolves the
``TODO(issue-#105)`` markers in ``backend/database/models.py`` lines 289,
352, and 412.

Column-name mapping vs. ``documentation/database/MODELAGEM_BANCO_DADOS.md``:

    FONTE              -> sources
      idFonte          -> id
      nome             -> name              (VARCHAR, UNIQUE)
      tipo             -> type              (engine | social | registry | api)
      ativa            -> is_active
      prioridade       -> priority
      statusSaude      -> health_status     (UNKNOWN | ACTIVE | DEGRADED | BROKEN)
      taxaSucesso      -> success_rate      (NUMERIC(5,4); 0.0000 – 1.0000)
      tempoMedioMs     -> avg_latency_ms
      ultimaVerificacao-> last_check_at

Two extra columns past the modelling document:

- ``total_attempts`` and ``total_successes`` — running counters used by
  :func:`src.source.service.update_telemetria_fonte` for O(1) telemetry
  updates. The cumulative running mean stays numerically stable and avoids
  divide-by-zero on the first sample, which a moving-window approach over
  ``success_rate`` alone could not guarantee.

FK back-fills: the ``source_id`` column on ``temporary_collection_results``
and ``collection_results`` was added by migration 0007 / 0011 with a
TODO marker pending the FONTE table; this migration finally wires both
constraints with ``ON DELETE RESTRICT`` so a source removal can never
orphan chain-of-custody rows.

Revision ID: 0019_sources_table
Revises: 0018_data_export_error
Create Date: 2026-05-04 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019_sources_table"
down_revision: str | Sequence[str] | None = "0018_data_export_error"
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
        "sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False, unique=True),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "health_status",
            sa.String(length=16),
            nullable=False,
            server_default="UNKNOWN",
        ),
        sa.Column("success_rate", sa.Numeric(5, 4), nullable=True),
        sa.Column("avg_latency_ms", sa.Integer(), nullable=True),
        sa.Column("total_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_successes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_sources_priority", "sources", ["priority"])
    op.create_index("ix_sources_is_active", "sources", ["is_active"])

    # Back-fill the FK constraints that 0007 / 0011 deferred to #105.
    op.create_foreign_key(
        "fk_temporary_collection_results_source_id",
        "temporary_collection_results",
        "sources",
        ["source_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_collection_results_source_id",
        "collection_results",
        "sources",
        ["source_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    _ensure_role_exists()
    op.execute("REVOKE ALL ON TABLE sources FROM api_worker")
    # api_worker reads + writes telemetry; admin operations (toggle, manual
    # health_status overrides) flow through the same GRANT — restricting
    # those further is a #62 follow-up.
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE sources TO api_worker")


def downgrade() -> None:
    op.execute("REVOKE ALL ON TABLE sources FROM api_worker")
    op.drop_constraint(
        "fk_collection_results_source_id",
        "collection_results",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_temporary_collection_results_source_id",
        "temporary_collection_results",
        type_="foreignkey",
    )
    op.drop_index("ix_sources_is_active", table_name="sources")
    op.drop_index("ix_sources_priority", table_name="sources")
    op.drop_table("sources")
