"""dossiers table — generated PDF dossier metadata

Issue #108. Adds the DOSSIE table from
``documentation/database/MODELAGEM_BANCO_DADOS.md`` — the metadata anchor
for each generated PDF dossier (the binary lives in object storage, owned
by another group, see #28). Required by the dossier-generation feature
(#17 / #21 / #74) and by the LGPD data-export endpoint.

Column-name mapping vs. the modelling document:

    DOSSIE -> dossiers
      idDossie         -> id
      idBusca          -> search_id        (FK searches.id, UNIQUE — 1:1)
      idGeradoPor      -> generated_by     (FK users.id)
      status           -> status           (DRAFT | FINAL | REVOKED)
      classificacao    -> classification   (PUBLIC | RESTRICTED | ...)
      tamanhoBytes     -> size_bytes
      tsaTokenRfc3161  -> tsa_token        (filled async after TSA round-trip)
      caminhoStorage   -> storage_path
      hash             -> sha256
      criadoEm         -> created_at

``search_id`` is UNIQUE: per issue #74 the relationship between a search
and its dossier is strictly 1:1 — a search may produce zero or one
dossier, never more.

The api_worker GRANT profile is INSERT + SELECT + UPDATE — finalised
dossiers are part of the chain-of-custody trail and the issue body
explicitly excludes this table from #79 pruning, but the API needs UPDATE
to drive status transitions DRAFT → FINAL → REVOKED. Issue #26's
permission matrix (migration 0008) defers per-table GRANTs for #105–#109
to each follow-up migration; this is the #108 contribution.

Revision ID: 0012_dossiers
Revises: 0011_collection_results
Create Date: 2026-05-02 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_dossiers"
down_revision: str | Sequence[str] | None = "0011_collection_results"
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
        "dossiers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "search_id",
            sa.Integer(),
            sa.ForeignKey("searches.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("generated_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("classification", sa.String(length=32), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tsa_token", sa.Text(), nullable=True),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_dossiers_generated_by", "dossiers", ["generated_by"])

    _ensure_role_exists()
    op.execute("REVOKE ALL ON TABLE dossiers FROM api_worker")
    op.execute("GRANT SELECT, INSERT, UPDATE ON TABLE dossiers TO api_worker")


def downgrade() -> None:
    op.execute("REVOKE ALL ON TABLE dossiers FROM api_worker")
    op.drop_index("ix_dossiers_generated_by", table_name="dossiers")
    op.drop_table("dossiers")
