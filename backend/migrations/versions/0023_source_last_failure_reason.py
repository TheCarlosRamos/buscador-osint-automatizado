"""sources.last_failure_reason — surface latest scrape failure on the dashboard

Issue #188 (follow-up to #179). The Saúde dos Scrapers dashboard already
renders a ``last_failure_reason`` field per source card, but the column
didn't exist on ``Source`` so the API always returned ``null`` and the
UI drew a ``—`` placeholder. This migration adds the column; the writer
in :func:`src.source.service.update_telemetria_fonte` is updated to
populate it on failure (and clear it on the next success).

The column is nullable Text — failure reasons are short human strings
(the scraper's exception message, truncated to 500 chars by the writer
to keep one row from blowing up the column).

Revision ID: 0023_source_last_failure_reason
Revises: 0022_teams_and_user_team_id
Create Date: 2026-05-05 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023_source_last_failure_reason"
down_revision: str | Sequence[str] | None = "0022_teams_and_user_team_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sources",
        sa.Column("last_failure_reason", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sources", "last_failure_reason")
