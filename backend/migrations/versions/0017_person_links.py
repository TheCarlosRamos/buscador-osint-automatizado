"""person_links table — cross-search person-graph linkage (#54)

When an inquiry runs multiple searches, the same individual surfaces as
multiple :class:`Person` rows (one per ``search_id``). This table holds
the edges that say "person A and person B are the same individual";
the orchestrator's link-builder fills it after every successful ETL
load, and ``get_canonical_person`` walks the graph to resolve a person
back to its connected component's canonical id.

Schema:

    person_links
      id                    PK
      person_a_id           FK persons.id   (lower of the pair, ordered)
      person_b_id           FK persons.id   (higher of the pair)
      inquiry_id            FK inquiries.id (NULL for cross-inquiry edges, rare)
      similarity_score      Numeric(4, 3)   (0.000 - 1.000)
      algorithm             String(32)      ("cpf_exact" | "email_exact" | ...)
      created_at            DateTime(tz)    server_default now()

UNIQUE (person_a_id, person_b_id) — ordered pair so (A, B) and (B, A)
collapse to a single row. Append-only GRANT (SELECT, INSERT) to
``api_worker``: links are immutable, mirroring the ``evidences`` profile.

Revision ID: 0017_person_links
Revises: 0016_person_structured_names
Create Date: 2026-05-03 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_person_links"
down_revision: str | Sequence[str] | None = "0016_person_structured_names"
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
        "person_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("person_a_id", sa.Integer(), sa.ForeignKey("persons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("person_b_id", sa.Integer(), sa.ForeignKey("persons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("inquiry_id", sa.Integer(), sa.ForeignKey("inquiries.id"), nullable=True),
        sa.Column("similarity_score", sa.Numeric(4, 3), nullable=False),
        sa.Column("algorithm", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("person_a_id", "person_b_id", name="uq_person_links_pair"),
    )
    op.create_index("ix_person_links_person_a_id", "person_links", ["person_a_id"])
    op.create_index("ix_person_links_person_b_id", "person_links", ["person_b_id"])
    op.create_index("ix_person_links_inquiry_id", "person_links", ["inquiry_id"])

    _ensure_role_exists()
    op.execute("REVOKE ALL ON TABLE person_links FROM api_worker")
    op.execute("GRANT SELECT, INSERT ON TABLE person_links TO api_worker")


def downgrade() -> None:
    op.execute("REVOKE ALL ON TABLE person_links FROM api_worker")
    op.drop_index("ix_person_links_inquiry_id", table_name="person_links")
    op.drop_index("ix_person_links_person_b_id", table_name="person_links")
    op.drop_index("ix_person_links_person_a_id", table_name="person_links")
    op.drop_table("person_links")
