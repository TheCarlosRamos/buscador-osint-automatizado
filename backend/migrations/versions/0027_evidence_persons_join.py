"""evidence_persons M:N join table — multi-person scrape attribution

Issue #232. ``Evidence.person_id`` (added by #222) is a single-valued
FK that anchors each new evidence row to the highest-confidence Person
from the same scrape. That's the right call for the dominant
1-person + N-evidence shape (a CPF lookup naming one individual + their
docs), but loses attribution when a scrape legitimately produces
multiple persons all related to the same media (a corporate registry
PDF naming a company + N directors).

This migration adds a join table:

    evidence_persons
      evidence_id   INTEGER NOT NULL  PK, FK evidences(id)  ON DELETE CASCADE
      person_id     INTEGER NOT NULL  PK, FK persons(id)    ON DELETE CASCADE
      weight        DOUBLE  NOT NULL  DEFAULT 0.0
      created_at    TIMESTAMPTZ NOT NULL

The join is additive: ``Evidence.person_id`` stays as the denormalised
primary anchor so existing callers don't need a JOIN; consumers that
need full attribution walk this table instead.

``ON DELETE CASCADE`` on both FKs — the link is incidental and a
deleted Person should drop dangling links rather than leaving orphan
rows. Chain-of-custody on the Evidence row itself is unaffected
(Evidence outlives Person via the SET NULL on ``Evidence.person_id``
from migration 0025).

Pre-#232 evidence rows produce no join rows: the ETL writes them only
on fresh runs; archived ScraperResults are not retained for backfill.

Revision ID: 0027_evidence_persons_join
Revises: 0026_source_plugin_metadata
Create Date: 2026-05-06 03:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_evidence_persons_join"
down_revision: str | Sequence[str] | None = "0026_source_plugin_metadata"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evidence_persons",
        sa.Column(
            "evidence_id",
            sa.Integer(),
            sa.ForeignKey("evidences.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "person_id",
            sa.Integer(),
            sa.ForeignKey("persons.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("weight", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    # Composite PK already covers ``(evidence_id, person_id)`` in that
    # column order — Postgres picks it for an evidence-led lookup. The
    # second index speeds up the reverse direction (person → evidence)
    # which the per-person evidence renderer will use once it lands.
    op.create_index(
        "ix_evidence_persons_person_id",
        "evidence_persons",
        ["person_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_evidence_persons_person_id", table_name="evidence_persons")
    op.drop_table("evidence_persons")
