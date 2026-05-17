"""sources.consecutive_failures — literal 3-in-a-row BROKEN trigger

Issue #23. The acceptance bullet reads "3 consecutive failures → BROKEN
→ Wazuh alert". Today the BROKEN transition is gated only by the
cumulative ``success_rate`` threshold over ``total_attempts`` (with a
``_MIN_SAMPLES`` floor) — which means a long-running source with a
high cumulative rate (e.g. 100 successes + 3 consecutive failures
≈ 0.97) is left ACTIVE even though its last batch is wholly broken,
violating the literal acceptance criterion and delaying the operator
alert.

This migration adds a parallel counter so :func:`_classify_health`
can OR the two rules: BROKEN if EITHER ``consecutive_failures >= 3``
OR the rate threshold trips. The rate rule stays in place to catch
the slow-burn "60% success" degradation that 3-in-a-row would miss.

    sources
      + consecutive_failures  INTEGER NOT NULL DEFAULT 0

NOT NULL with a server-side default of 0 backfills existing rows
correctly (a source with no recent failure history starts at 0). The
writer in :func:`src.source.service.update_telemetria_fonte`
increments on failure and resets to 0 on success.

Revision ID: 0028_source_consecutive_failures
Revises: 0027_evidence_persons_join
Create Date: 2026-05-07 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028_source_consecutive_failures"
down_revision: str | Sequence[str] | None = "0027_evidence_persons_join"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sources",
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("sources", "consecutive_failures")
