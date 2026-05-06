"""inquiries case-management metadata + audit_logs who/where columns

Adds the DLD (Dicionario Logico de Dados) case-management fields that the
modelling document requires for INVESTIGACAO and the LGPD-compliant trail
on AuditLog.

    inquiries
      + inquiry_number        VARCHAR(100) NULL  -- external case number
      + requesting_authority  VARCHAR(255) NULL  -- who asked for the case
      + deadline              DATE NULL          -- legal/operational due date
      + classification        VARCHAR(32) NULL   -- confidentiality label

    audit_logs
      + user_id               INTEGER NULL FK users(id) (indexed)
      + target_table          VARCHAR(100) NULL  -- table the action touched
      + source_ip             VARCHAR(45) NULL   -- IPv4/IPv6 of the actor
      + user_agent            TEXT NULL          -- HTTP UA string

All columns are NULL because every existing row pre-dates this migration.

Revision ID: 0021_inquiry_audit_dld_columns
Revises: 0020_evidence_tsa_cert_metadata
Create Date: 2026-05-04 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_inquiry_audit_dld_columns"
down_revision: str | Sequence[str] | None = "0020_evidence_tsa_cert_metadata"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("inquiries", sa.Column("inquiry_number", sa.String(length=100), nullable=True))
    op.add_column("inquiries", sa.Column("requesting_authority", sa.String(length=255), nullable=True))
    op.add_column("inquiries", sa.Column("deadline", sa.Date(), nullable=True))
    op.add_column("inquiries", sa.Column("classification", sa.String(length=32), nullable=True))

    op.add_column(
        "audit_logs",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
    )
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])
    op.add_column("audit_logs", sa.Column("target_table", sa.String(length=100), nullable=True))
    op.add_column("audit_logs", sa.Column("source_ip", sa.String(length=45), nullable=True))
    op.add_column("audit_logs", sa.Column("user_agent", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("audit_logs", "user_agent")
    op.drop_column("audit_logs", "source_ip")
    op.drop_column("audit_logs", "target_table")
    op.drop_index("ix_audit_logs_user_id", table_name="audit_logs")
    op.drop_column("audit_logs", "user_id")

    op.drop_column("inquiries", "classification")
    op.drop_column("inquiries", "deadline")
    op.drop_column("inquiries", "requesting_authority")
    op.drop_column("inquiries", "inquiry_number")
