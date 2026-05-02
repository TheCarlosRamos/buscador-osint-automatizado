"""lifecycle tables: temporary_collection_results + data_exports

Issue #26 (sub-task #26-D). Adds the two tables that #79 (data-pruning
routines) consumes:

- ``temporary_collection_results`` — staging area for raw scrapes before
  ETL promotion. Pruned by ``expires_at``.
- ``data_exports`` — LGPD data-export packet metadata (binary lives in
  object storage). Pruned by ``generated_at`` + retention window.

Five other tables from the modelling document (FONTE, CRITERIO_BUSCA,
RESULTADO_COLETA, DOSSIE, NOTIFICACAO) are deferred to follow-up issues
#105, #106, #107, #108, #109 — see the TODO markers in
``backend/database/models.py``.

Column-name mapping vs. documentation/database/MODELAGEM_BANCO_DADOS.md:

    RESULTADO_COLETA_TEMPORARIA -> temporary_collection_results
      idResultado     -> id
      idBusca         -> search_id            (FK searches.id)
      idFonte         -> source_id            (FK sources.id deferred to #105)
      status          -> status
      dadosBrutosJSON -> raw_data
      tamanhoBytes    -> size_bytes
      hashConteudo    -> content_hash
      tentativas      -> attempts
      ultimoErro      -> last_error
      coletadoEm      -> collected_at
      expiraEm        -> expires_at

    EXPORTACAO_DADOS -> data_exports
      idExportacao   -> id
      idSolicitante  -> requested_by         (FK users.id)
      idTitular      -> subject_id           (FK persons.id, nullable)
      escopoJSON     -> scope
      status         -> status
      hashArquivo    -> file_hash
      caminhoStorage -> storage_path
      geradoEm       -> generated_at

Revision ID: 0007_lifecycle_tables
Revises: 0006_partition_audit_logs
Create Date: 2026-05-01 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_lifecycle_tables"
down_revision: str | Sequence[str] | None = "0006_partition_audit_logs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "temporary_collection_results",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("search_id", sa.Integer(), sa.ForeignKey("searches.id"), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("raw_data", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_temporary_collection_results_search_id",
        "temporary_collection_results",
        ["search_id"],
    )
    op.create_index(
        "ix_temporary_collection_results_source_id",
        "temporary_collection_results",
        ["source_id"],
    )
    op.create_index(
        "ix_temporary_collection_results_expires_at",
        "temporary_collection_results",
        ["expires_at"],
    )

    op.create_table(
        "data_exports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("subject_id", sa.Integer(), sa.ForeignKey("persons.id"), nullable=True),
        sa.Column("scope", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("file_hash", sa.String(length=64), nullable=True),
        sa.Column("storage_path", sa.Text(), nullable=True),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_data_exports_requested_by", "data_exports", ["requested_by"])
    op.create_index("ix_data_exports_subject_id", "data_exports", ["subject_id"])
    op.create_index("ix_data_exports_generated_at", "data_exports", ["generated_at"])


def downgrade() -> None:
    op.drop_index("ix_data_exports_generated_at", table_name="data_exports")
    op.drop_index("ix_data_exports_subject_id", table_name="data_exports")
    op.drop_index("ix_data_exports_requested_by", table_name="data_exports")
    op.drop_table("data_exports")

    op.drop_index(
        "ix_temporary_collection_results_expires_at",
        table_name="temporary_collection_results",
    )
    op.drop_index(
        "ix_temporary_collection_results_source_id",
        table_name="temporary_collection_results",
    )
    op.drop_index(
        "ix_temporary_collection_results_search_id",
        table_name="temporary_collection_results",
    )
    op.drop_table("temporary_collection_results")
