"""Add structured-name columns to persons (issue #55)

Splits the canonical full name into queryable components (first /
middle / surname / suffix) so dossiers can render names formally and
the cross-search dedup graph (#54) can match on surname-equality.

The columns are nullable so existing rows on dev databases stay valid;
the persons service (``process_person``) populates them on every new
write via :func:`src.etl.name_parsing.parse_brazilian_name`.

The ``surname`` column is indexed because issue #54's link-builder
queries every person in an inquiry by surname; an unindexed scan would
balloon as the inquiry's person count grows.

No GRANT changes: ``persons`` already has ``SELECT, INSERT, UPDATE``
for ``api_worker`` (migration 0008).

Revision ID: 0016_person_structured_names
Revises: 0015_evidence_verify_and_amend
Create Date: 2026-05-03 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016_person_structured_names"
down_revision: str | Sequence[str] | None = "0015_evidence_verify_and_amend"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("persons", sa.Column("first_name", sa.String(length=128), nullable=True))
    op.add_column("persons", sa.Column("middle_names", sa.String(length=255), nullable=True))
    op.add_column("persons", sa.Column("surname", sa.String(length=128), nullable=True))
    op.add_column("persons", sa.Column("suffix", sa.String(length=32), nullable=True))
    op.create_index("ix_persons_surname", "persons", ["surname"])


def downgrade() -> None:
    op.drop_index("ix_persons_surname", table_name="persons")
    op.drop_column("persons", "suffix")
    op.drop_column("persons", "surname")
    op.drop_column("persons", "middle_names")
    op.drop_column("persons", "first_name")
