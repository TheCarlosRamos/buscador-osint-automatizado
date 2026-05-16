"""Unit tests for the scan_timeouts watchdog and its wiring (#265).

Covers three things that changed:
  1. beat_schedules.py — scan-orchestration-timeouts entry is present and correct.
  2. celery_app.py     — src.orchestration.timeout_watchdog is in imports tuple.
  3. timeout_watchdog.py — task logic: flips dispatched/running → partial,
                           skips searches not yet past cutoff, idempotent on
                           already-terminal rows.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from celery.schedules import schedule as interval_schedule
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import Inquiry, Search, User
from src.orchestration import timeout_watchdog as watchdog_module


# ---------------------------------------------------------------------------
# Shared DB fixture (SQLite in-memory, same pattern as test_dossier_tasks.py)
# ---------------------------------------------------------------------------


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=True, future=True)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


class _NoCloseProxy:
    """Wraps the test Session so the task's ``finally: session.close()``
    doesn't tear down the fixture's session."""

    def __init__(self, target: Session) -> None:
        self._target = target

    def __getattr__(self, name: str):
        return getattr(self._target, name)

    def close(self) -> None:
        pass


@pytest.fixture
def stub_session(monkeypatch: pytest.MonkeyPatch, db: Session) -> Session:
    """Redirect the watchdog's SessionLocal() to our in-memory session."""
    monkeypatch.setattr(watchdog_module, "SessionLocal", lambda: _NoCloseProxy(db))
    return db


def _seed_user_and_inquiry(db: Session) -> tuple[User, Inquiry]:
    user = User(name="Agente", email="a@pcdf.br", password_hash="x", role="INVESTIGATOR", status="active")
    db.add(user)
    db.flush()
    inquiry = Inquiry(code="0001-2026.0001.00001.0001")
    db.add(inquiry)
    db.flush()
    return user, inquiry


def _make_search(
    db: Session,
    *,
    status: str,
    age_seconds: int,
    user: User | None = None,
    inquiry: Inquiry | None = None,
) -> Search:
    if user is None or inquiry is None:
        user, inquiry = _seed_user_and_inquiry(db)
    search = Search(
        query="*",
        status=status,
        created_by=user.id,
        inquiry_id=inquiry.id,
        created_at=datetime.now(UTC) - timedelta(seconds=age_seconds),
    )
    db.add(search)
    db.flush()
    return search


# ---------------------------------------------------------------------------
# 1. BEAT_SCHEDULE wiring
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestBeatScheduleWiring:
    def test_scan_timeouts_entry_exists(self):
        from src.queue.beat_schedules import BEAT_SCHEDULE

        assert "scan-orchestration-timeouts" in BEAT_SCHEDULE

    def test_scan_timeouts_task_name(self):
        from src.queue.beat_schedules import BEAT_SCHEDULE

        entry = BEAT_SCHEDULE["scan-orchestration-timeouts"]
        assert entry["task"] == "src.orchestration.scan_timeouts"

    def test_scan_timeouts_schedule_is_60s(self):
        from src.queue.beat_schedules import BEAT_SCHEDULE

        entry = BEAT_SCHEDULE["scan-orchestration-timeouts"]
        sched = entry["schedule"]
        assert isinstance(sched, interval_schedule)
        assert sched.run_every.total_seconds() == 60.0

    def test_scan_timeouts_queue_is_default(self):
        from src.queue.beat_schedules import BEAT_SCHEDULE

        entry = BEAT_SCHEDULE["scan-orchestration-timeouts"]
        assert entry["options"]["queue"] == "default"


# ---------------------------------------------------------------------------
# 2. celery_app imports tuple
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestCeleryAppImports:
    def test_timeout_watchdog_in_imports(self):
        from src.core.celery_app import app

        assert "src.orchestration.timeout_watchdog" in app.conf.imports

    def test_restamp_tasks_in_imports(self):
        from src.core.celery_app import app

        assert "src.queue.restamp_tasks" in app.conf.imports


# ---------------------------------------------------------------------------
# 3. scan_timeouts task logic
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestScanTimeoutsTask:
    def test_flips_dispatched_search_past_cutoff(self, stub_session: Session):
        """A dispatched search older than scraper_timeout_seconds → partial."""
        search = _make_search(stub_session, status="dispatched", age_seconds=400)
        stub_session.commit()

        result = watchdog_module.scan_timeouts.run()

        stub_session.refresh(search)
        assert search.status == "partial"
        assert result["flipped"] == 1
        assert result["candidates"] == 1

    def test_flips_running_search_past_cutoff(self, stub_session: Session):
        """A running search older than scraper_timeout_seconds → partial."""
        search = _make_search(stub_session, status="running", age_seconds=400)
        stub_session.commit()

        result = watchdog_module.scan_timeouts.run()

        stub_session.refresh(search)
        assert search.status == "partial"
        assert result["flipped"] == 1

    def test_skips_search_not_yet_past_cutoff(self, stub_session: Session):
        """A dispatched search younger than the timeout is left untouched."""
        search = _make_search(stub_session, status="dispatched", age_seconds=10)
        stub_session.commit()

        result = watchdog_module.scan_timeouts.run()

        stub_session.refresh(search)
        assert search.status == "dispatched"
        assert result["candidates"] == 0
        assert result["flipped"] == 0

    def test_idempotent_on_already_partial(self, stub_session: Session):
        """Re-running on a partial search does not re-flip or duplicate audits."""
        search = _make_search(stub_session, status="partial", age_seconds=400)
        stub_session.commit()

        result = watchdog_module.scan_timeouts.run()

        stub_session.refresh(search)
        assert search.status == "partial"
        assert result["candidates"] == 0
        assert result["flipped"] == 0

    def test_idempotent_on_completed(self, stub_session: Session):
        """completed rows are never demoted to partial."""
        search = _make_search(stub_session, status="completed", age_seconds=400)
        stub_session.commit()

        result = watchdog_module.scan_timeouts.run()

        stub_session.refresh(search)
        assert search.status == "completed"
        assert result["flipped"] == 0

    def test_flips_multiple_stuck_searches(self, stub_session: Session):
        """All stuck searches past the cutoff are flipped in one run."""
        user, inquiry = _seed_user_and_inquiry(stub_session)
        s1 = _make_search(stub_session, status="dispatched", age_seconds=400, user=user, inquiry=inquiry)
        s2 = _make_search(stub_session, status="running", age_seconds=600, user=user, inquiry=inquiry)
        _make_search(stub_session, status="dispatched", age_seconds=10, user=user, inquiry=inquiry)  # too young
        _make_search(stub_session, status="completed", age_seconds=400, user=user, inquiry=inquiry)  # terminal
        stub_session.commit()

        result = watchdog_module.scan_timeouts.run()

        stub_session.refresh(s1)
        stub_session.refresh(s2)
        assert s1.status == "partial"
        assert s2.status == "partial"
        assert result["candidates"] == 2
        assert result["flipped"] == 2

    def test_publisher_failure_does_not_abort_flip(self, stub_session: Session, monkeypatch: pytest.MonkeyPatch):
        """If KafkaEventPublisher init fails, the watchdog still flips the search."""
        monkeypatch.setattr(watchdog_module, "_publisher", None)
        monkeypatch.setattr(
            watchdog_module.KafkaEventPublisher,
            "__init__",
            lambda self: (_ for _ in ()).throw(RuntimeError("kafka down")),
        )

        search = _make_search(stub_session, status="dispatched", age_seconds=400)
        stub_session.commit()

        result = watchdog_module.scan_timeouts.run()

        stub_session.refresh(search)
        assert search.status == "partial"
        assert result["flipped"] == 1
