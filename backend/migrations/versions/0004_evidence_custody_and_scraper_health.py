"""evidence chain-of-custody columns and scraper_health table

Issue #26 (sub-task #26-A). Adds the chain-of-custody columns required by
CPP Art. 158-B (TSA token, read-only flag, collected-by, inquiry FK) plus the
``scraper_health`` table that tracks per-scraper status (ACTIVE / DEGRADED /
BROKEN).

Column-name mapping vs. documentation/database/MODELAGEM_BANCO_DADOS.md
(English in code, Portuguese in the modelling document):

    EVIDENCIA          -> evidences
      tsaTokenRfc3161  -> tsa_token
      somenteLeitura   -> read_only
      coletadoPor      -> collected_by   (FK USUARIO.idUsuario -> users.id)
      idInquerito      -> inquiry_id     (FK INQUERITO.idInquerito -> inquiries.id)

    SAUDE_SCRAPER      -> scraper_health
      idSaude          -> id
      nomeScraper      -> scraper_name
      status           -> status         (ACTIVE / DEGRADED / BROKEN)
      ultimaChecagemEm -> last_check_at
      mensagem         -> message

Primary-key type stays INTEGER (the issue spec requested UUID; we keep INT for
parity with the existing schema and to avoid a breaking change on the auth
tables — see plan note for #26-A).

Revision ID: 0004_evidence_custody_and_scraper_health
Revises: 0003_seed_bootstrap_admin
Create Date: 2026-05-01 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_evidence_custody_health"
down_revision: str | Sequence[str] | None = "0003_seed_bootstrap_admin"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("evidences", sa.Column("inquiry_id", sa.Integer(), nullable=True))
    op.add_column("evidences", sa.Column("collected_by", sa.Integer(), nullable=True))
    op.add_column("evidences", sa.Column("tsa_token", sa.Text(), nullable=True))
    op.add_column(
        "evidences",
        sa.Column("read_only", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_foreign_key(
        "fk_evidences_inquiry_id",
        "evidences",
        "inquiries",
        ["inquiry_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_evidences_collected_by",
        "evidences",
        "users",
        ["collected_by"],
        ["id"],
    )
    op.create_index("ix_evidences_inquiry_id", "evidences", ["inquiry_id"])
    op.create_index("ix_evidences_collected_by", "evidences", ["collected_by"])

    op.create_table(
        "scraper_health",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scraper_name", sa.String(length=128), nullable=False, unique=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="ACTIVE"),
        sa.Column("last_check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("scraper_health")
    op.drop_index("ix_evidences_collected_by", table_name="evidences")
    op.drop_index("ix_evidences_inquiry_id", table_name="evidences")
    op.drop_constraint("fk_evidences_collected_by", "evidences", type_="foreignkey")
    op.drop_constraint("fk_evidences_inquiry_id", "evidences", type_="foreignkey")
    op.drop_column("evidences", "read_only")
    op.drop_column("evidences", "tsa_token")
    op.drop_column("evidences", "collected_by")
    op.drop_column("evidences", "inquiry_id")
