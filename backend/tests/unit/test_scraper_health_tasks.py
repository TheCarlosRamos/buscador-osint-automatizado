"""Unit tests for the ``scraper_health_history`` Beat tasks (issue #189).

Covers :func:`sample_scraper_health_session` (the per-tick sampler) and
:func:`prune_scraper_health_history_session` (the daily 90d sweep). The
celery ``@shared_task`` wrappers are not exercised here — they only build a
SessionLocal and delegate; the testable behaviour lives in the helpers.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import ScraperHealthHistory, Source
from src.queue.tasks import (
    prune_scraper_health_history_session,
    sample_scraper_health_session,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=True, future=True)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _seed_sources(db: Session) -> tuple[Source, Source, Source]:
    now = datetime.now(UTC) - timedelta(minutes=1)
    active = Source(
        name="cnpj",
        type="public-registry",
        health_status="ACTIVE",
        success_rate=0.987,
        avg_latency_ms=412,
        total_attempts=900,
        total_successes=888,
        last_check_at=now,
    )
    degraded = Source(
        name="social",
        type="social",
        health_status="DEGRADED",
        success_rate=0.62,
        avg_latency_ms=2900,
        total_attempts=400,
        total_successes=248,
        last_check_at=now,
        last_failure_reason="HTTP 429",
    )
    never_checked = Source(
        name="legacy",
        type="public-registry",
        # last_check_at stays NULL — should be skipped by the sampler.
    )
    db.add_all([active, degraded, never_checked])
    db.commit()
    return active, degraded, never_checked


class TestSampleScraperHealthSession:
    def test_writes_one_row_per_active_source_skips_never_checked(self, db: Session):
        active, degraded, _ = _seed_sources(db)

        summary = sample_scraper_health_session(db)
        db.commit()

        assert summary == {"sampled": 2, "skipped": 1}

        rows = list(db.execute(select(ScraperHealthHistory)).scalars())
        assert len(rows) == 2
        by_source = {row.source_id: row for row in rows}
        assert active.id in by_source
        assert degraded.id in by_source

    def test_sampled_row_mirrors_source_telemetry(self, db: Session):
        _, degraded, _ = _seed_sources(db)

        sample_scraper_health_session(db)
        db.commit()

        row = db.execute(select(ScraperHealthHistory).where(ScraperHealthHistory.source_id == degraded.id)).scalar_one()
        assert row.health_status == "DEGRADED"
        assert float(row.success_rate) == pytest.approx(0.62, rel=1e-3)
        assert row.avg_latency_ms == 2900
        assert row.last_failure_reason == "HTTP 429"
        assert row.sampled_at is not None

    def test_no_sources_means_no_rows_no_errors(self, db: Session):
        summary = sample_scraper_health_session(db)
        db.commit()
        assert summary == {"sampled": 0, "skipped": 0}
        assert db.execute(select(ScraperHealthHistory)).first() is None


class TestPruneScraperHealthHistorySession:
    def test_deletes_only_rows_older_than_cutoff(self, db: Session):
        active, _, _ = _seed_sources(db)
        now = datetime.now(UTC)
        old = ScraperHealthHistory(
            source_id=active.id,
            sampled_at=now - timedelta(days=120),
            health_status="ACTIVE",
            success_rate=0.9,
            avg_latency_ms=500,
        )
        recent = ScraperHealthHistory(
            source_id=active.id,
            sampled_at=now - timedelta(days=30),
            health_status="ACTIVE",
            success_rate=0.95,
            avg_latency_ms=480,
        )
        db.add_all([old, recent])
        db.commit()

        cutoff = now - timedelta(days=90)
        deleted = prune_scraper_health_history_session(db, cutoff=cutoff)
        db.commit()

        assert deleted == 1
        remaining = list(db.execute(select(ScraperHealthHistory)).scalars())
        assert len(remaining) == 1
        assert remaining[0].id == recent.id

    def test_empty_table_returns_zero(self, db: Session):
        cutoff = datetime.now(UTC) - timedelta(days=90)
        assert prune_scraper_health_history_session(db, cutoff=cutoff) == 0
