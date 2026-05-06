"""Track who created each search and who owns each inquiry

Issue #72. The investigacao service needs to answer two queries that the
current schema can't satisfy:

- ``get_buscas_por_usuario(id_usuario)`` — list every search a user kicked
  off.
- ``list_inqueritos_por_agente(id_agente)`` — list every inquiry assigned to
  an agent.

This migration adds the two FK columns the service needs:

    searches.created_by              -> FK users.id (nullable, indexed)
    inquiries.responsible_agent_id   -> FK users.id (nullable, indexed)

Both are nullable so existing rows on dev / test databases stay valid; new
rows persisted through the service get them populated.

No GRANT changes are needed: ``searches`` and ``inquiries`` already carry
api_worker permissions via 0008 (operational read/write) and column-level
grants are inherited from the table grant.

Revision ID: 0014_search_creator_inquiry_agent
Revises: 0013_notifications
Create Date: 2026-05-03 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_search_creator_inquiry_agent"
down_revision: str | Sequence[str] | None = "0013_notifications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "searches",
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
    )
    op.create_index("ix_searches_created_by", "searches", ["created_by"])

    op.add_column(
        "inquiries",
        sa.Column("responsible_agent_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
    )
    op.create_index("ix_inquiries_responsible_agent_id", "inquiries", ["responsible_agent_id"])


def downgrade() -> None:
    op.drop_index("ix_inquiries_responsible_agent_id", table_name="inquiries")
    op.drop_column("inquiries", "responsible_agent_id")

    op.drop_index("ix_searches_created_by", table_name="searches")
    op.drop_column("searches", "created_by")
