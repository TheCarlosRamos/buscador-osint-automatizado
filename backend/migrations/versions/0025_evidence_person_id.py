"""evidences.person_id FK — link evidence rows to extracted Person

Issue #222. The ETL pipeline produces ``Person`` rows during the load
stage, but never associates each new ``Evidence`` row with the person
it contributed to. The dossier renderer (#17) needs that linkage to
group evidence under the extracted person ("here is everything we
found about João da Silva") instead of dumping a flat evidence list.

This migration adds:

    evidences
      + person_id  INTEGER NULL  -- FK persons(id), ON DELETE SET NULL

Plus an index on ``person_id`` so the dossier renderer's
"evidence per person" query doesn't scan the whole evidences table.

NULL on every existing row is intentional: pre-#222 evidence was
loaded without the linkage; backfilling would require re-running the
ETL against archived ScraperResults which the system does not retain.
The orphan rows stay visible in the dossier as "evidence not yet
linked" until a re-run.

The FK uses ``ON DELETE SET NULL`` — chain-of-custody evidence must
outlive a deleted person row (mirrors ``parent_evidence_id`` on the
same table for the same reason).

Revision ID: 0025_evidence_person_id
Revises: 0024_scraper_health_history
Create Date: 2026-05-06 01:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025_evidence_person_id"
down_revision: str | Sequence[str] | None = "0024_scraper_health_history"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("evidences", sa.Column("person_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_evidences_person_id",
        "evidences",
        "persons",
        ["person_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_evidences_person_id", "evidences", ["person_id"])


def downgrade() -> None:
    op.drop_index("ix_evidences_person_id", table_name="evidences")
    op.drop_constraint("fk_evidences_person_id", "evidences", type_="foreignkey")
    op.drop_column("evidences", "person_id")
