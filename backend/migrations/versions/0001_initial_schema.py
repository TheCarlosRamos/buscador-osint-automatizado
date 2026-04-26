"""initial schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-04-23 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "inquiries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=64), nullable=False, unique=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="open"),
        sa.Column("minimization_profile", sa.String(length=32), nullable=False, server_default="default"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "searches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("inquiry_id", sa.Integer(), sa.ForeignKey("inquiries.id"), nullable=True),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="running"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_searches_inquiry_id", "searches", ["inquiry_id"])

    op.create_table(
        "evidences",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("search_id", sa.Integer(), sa.ForeignKey("searches.id"), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_evidences_search_id", "evidences", ["search_id"])

    op.create_table(
        "persons",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("search_id", sa.Integer(), sa.ForeignKey("searches.id"), nullable=False),
        sa.Column("full_name_normalized", sa.String(length=255), nullable=False),
        sa.Column("name_dedup_key", sa.String(length=255), nullable=False),
        sa.Column("names_aliases", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("phones", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("emails", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("addresses", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("extras", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("confidence_score", sa.Numeric(precision=4, scale=3), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_persons_search_id", "persons", ["search_id"])
    op.create_index("ix_persons_search_name", "persons", ["search_id", "full_name_normalized"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("search_id", sa.Integer(), sa.ForeignKey("searches.id"), nullable=True),
        sa.Column("actor", sa.String(length=128), nullable=False, server_default="system"),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=True),
        sa.Column("entity_id", sa.String(length=64), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_logs_search_id", "audit_logs", ["search_id"])


def downgrade() -> None:
    op.drop_index("ix_audit_logs_search_id", table_name="audit_logs")
    op.drop_index("ix_audit_logs_action", table_name="audit_logs")
    op.drop_table("audit_logs")
    op.drop_index("ix_persons_search_name", table_name="persons")
    op.drop_index("ix_persons_search_id", table_name="persons")
    op.drop_table("persons")
    op.drop_index("ix_evidences_search_id", table_name="evidences")
    op.drop_table("evidences")
    op.drop_index("ix_searches_inquiry_id", table_name="searches")
    op.drop_table("searches")
    op.drop_table("inquiries")
