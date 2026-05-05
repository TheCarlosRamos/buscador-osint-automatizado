"""scraper_health_history — per-source telemetry samples for the dashboard

Issue #189 (follow-up to #179). PR #185 closed #179 and shipped only the
current snapshot path of ``GET /api/scrapers/health``; the ``?history=true``
flag in the original spec was deferred until a sample-store table existed.
This migration creates that store. The Beat job
``src.queue.tasks.sample_scraper_health`` writes one row per active+checked
source on each tick (every 5 minutes) and the daily
``src.queue.tasks.prune_scraper_health_history`` task drops rows older than
90 days, keeping the table bounded.

Columns mirror the live telemetry on ``Source`` (``health_status``,
``success_rate``, ``avg_latency_ms``, ``last_failure_reason``) plus a
``sampled_at`` timestamp. The composite index on ``(source_id, sampled_at
DESC)`` drives both the per-source paginated read (one source, latest
first) and the prune sweep (range scan on ``sampled_at``); a separate
``ix_*_sampled_at`` index would be redundant because the prune ``WHERE``
clause is on ``sampled_at`` only and Postgres can use the leading
``source_id`` column scan order via index-only access for the delete plan.

The FK uses ``ON DELETE CASCADE`` because history rows have no value
without their ``Source`` — unlike ``collection_results`` (RESTRICT, since
chain-of-custody must outlive a source removal), losing telemetry for a
deleted source is the correct behaviour.

Revision ID: 0024_scraper_health_history
Revises: 0023_source_last_failure_reason
Create Date: 2026-05-05 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024_scraper_health_history"
down_revision: str | Sequence[str] | None = "0023_source_last_failure_reason"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "scraper_health_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "source_id",
            sa.Integer(),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "sampled_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("health_status", sa.String(length=16), nullable=False),
        sa.Column("success_rate", sa.Numeric(5, 4), nullable=True),
        sa.Column("avg_latency_ms", sa.Integer(), nullable=True),
        sa.Column("last_failure_reason", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_scraper_health_history_source_sampled",
        "scraper_health_history",
        ["source_id", sa.text("sampled_at DESC")],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_scraper_health_history_source_sampled",
        table_name="scraper_health_history",
    )
    op.drop_table("scraper_health_history")
