"""Unit tests for the read-side orchestration service (issue #21 PR 4).

Covers :func:`get_search_status`, :func:`get_search_results`, and
:func:`handle_partial_completion`. The fakeredis fixture seeds the
per-worker keys the orchestrator reads from.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import fakeredis
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import AuditLog, Evidence, Inquiry, Search
from src.audit import record_audit
from src.orchestration.service import (
    ResultsNotReadyError,
    UnknownSearchError,
    get_search_results,
    get_search_status,
    handle_partial_completion,
)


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


@pytest.fixture
def redis_client() -> fakeredis.FakeRedis:
    return fakeredis.FakeRedis(decode_responses=True)


def _seed_search(db: Session, *, status: str = "running", created_by: int | None = None) -> int:
    inquiry = Inquiry(code="INQ-OS-1")
    db.add(inquiry)
    db.flush()
    search = Search(
        inquiry_id=inquiry.id,
        query="test",
        status=status,
        created_by=created_by,
    )
    db.add(search)
    db.flush()
    return search.id


def _seed_audit(db: Session, *, search_id: int, action: str) -> None:
    record_audit(
        db,
        actor="system:test",
        action=action,
        target_table="searches",
        target_id=search_id,
        ip=None,
        user_agent=None,
        details={"search_id": search_id, "foo": "bar"},
    )


def _seed_worker_key(redis: fakeredis.FakeRedis, *, search_id: int, worker: str, payload: dict) -> None:
    redis.set(f"task:{search_id}:status:{worker}", json.dumps(payload))


@pytest.mark.unit
class TestGetSearchStatus:
    def test_returns_status_and_audit_trail(self, db: Session):
        search_id = _seed_search(db)
        _seed_audit(db, search_id=search_id, action="search.create")
        _seed_audit(db, search_id=search_id, action="search.orchestrate.dispatch")

        result = get_search_status(db, search_id)
        assert result["search_id"] == search_id
        assert result["status"] == "running"
        actions = [row["action"] for row in result["audit_trail"]]
        assert "search.orchestrate.dispatch" in actions
        # No Redis client → workers dict is empty.
        assert result["workers"] == {}

    def test_includes_per_worker_status_from_redis(self, db: Session, redis_client: fakeredis.FakeRedis):
        search_id = _seed_search(db)
        _seed_worker_key(
            redis_client,
            search_id=search_id,
            worker="dodf",
            payload={"status": "running", "started_at": "2026-05-03T00:00:00Z"},
        )
        _seed_worker_key(
            redis_client,
            search_id=search_id,
            worker="receita",
            payload={"status": "completed", "evidence_count": 3},
        )

        result = get_search_status(db, search_id, redis_client=redis_client)
        assert set(result["workers"].keys()) == {"dodf", "receita"}
        assert result["workers"]["dodf"]["status"] == "running"
        assert result["workers"]["receita"]["evidence_count"] == 3

    def test_unknown_search_raises(self, db: Session):
        with pytest.raises(UnknownSearchError):
            get_search_status(db, 9999)

    def test_malformed_redis_payload_surfaces_as_error(self, db: Session, redis_client: fakeredis.FakeRedis):
        """A worker writing garbage shouldn't break the whole endpoint —
        the entry surfaces as ``status=error`` and operators can see it."""
        search_id = _seed_search(db)
        redis_client.set(f"task:{search_id}:status:bad", "not-json{{")

        result = get_search_status(db, search_id, redis_client=redis_client)
        assert result["workers"]["bad"]["status"] == "error"

    def test_audit_trail_is_newest_first(self, db: Session):
        search_id = _seed_search(db)
        _seed_audit(db, search_id=search_id, action="action.first")
        _seed_audit(db, search_id=search_id, action="action.second")

        trail = get_search_status(db, search_id)["audit_trail"]
        # The most recently written row appears first.
        assert trail[0]["action"] == "action.second"


@pytest.mark.unit
class TestGetSearchResults:
    def test_completed_search_returns_aggregated_data(self, db: Session):
        search_id = _seed_search(db, status="completed")
        # Seed an evidence row so the dossier aggregator has something
        # to surface — read_only=True is the consolidation proxy.
        db.add(
            Evidence(
                search_id=search_id,
                source="test",
                source_url="https://example.test/x",
                storage_path="path",
                sha256="0" * 64,
                content_type="application/pdf",
                read_only=True,
            )
        )
        db.flush()

        result = get_search_results(db, search_id)
        assert result["status"] == "completed"
        assert result["search"]["id"] == search_id
        assert len(result["evidences"]) == 1

    def test_partial_search_also_returns_results(self, db: Session):
        search_id = _seed_search(db, status="partial")
        result = get_search_results(db, search_id)
        assert result["status"] == "partial"

    def test_running_search_raises_results_not_ready(self, db: Session):
        search_id = _seed_search(db, status="running")
        with pytest.raises(ResultsNotReadyError):
            get_search_results(db, search_id)

    def test_dispatched_search_raises_results_not_ready(self, db: Session):
        search_id = _seed_search(db, status="dispatched")
        with pytest.raises(ResultsNotReadyError):
            get_search_results(db, search_id)

    def test_unknown_search_raises(self, db: Session):
        with pytest.raises(UnknownSearchError):
            get_search_results(db, 9999)


@pytest.mark.unit
class TestHandlePartialCompletion:
    def test_flips_running_search_to_partial(self, db: Session):
        search_id = _seed_search(db, status="running")
        result = handle_partial_completion(db, search_id, timeout_seconds=300)
        assert result is not None
        assert result.status == "partial"

    def test_flips_dispatched_search_to_partial(self, db: Session):
        search_id = _seed_search(db, status="dispatched")
        result = handle_partial_completion(db, search_id, timeout_seconds=300)
        assert result is not None
        assert result.status == "partial"

    def test_does_not_demote_completed_search(self, db: Session):
        search_id = _seed_search(db, status="completed")
        result = handle_partial_completion(db, search_id, timeout_seconds=300)
        # Idempotent: completed stays completed even when the watchdog
        # tries to flip it.
        assert result is None
        search = db.get(Search, search_id)
        assert search is not None
        assert search.status == "completed"

    def test_does_not_demote_partial_search(self, db: Session):
        search_id = _seed_search(db, status="partial")
        result = handle_partial_completion(db, search_id, timeout_seconds=300)
        assert result is None
        search = db.get(Search, search_id)
        assert search is not None
        assert search.status == "partial"

    def test_unknown_search_returns_none(self, db: Session):
        # Watchdog tolerates a row that disappeared between the SELECT
        # and the UPDATE — returns None, no exception.
        assert handle_partial_completion(db, 9999, timeout_seconds=300) is None

    def test_writes_audit_row_with_previous_status(self, db: Session):
        search_id = _seed_search(db, status="running")
        handle_partial_completion(db, search_id, timeout_seconds=300)
        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "search.partial_completion")).scalars())
        assert len(rows) == 1
        assert rows[0].payload["from"] == "running"
        assert rows[0].payload["timeout_seconds"] == 300

    def test_publishes_search_completed_with_partial_flag(self, db: Session):
        search_id = _seed_search(db, status="running")

        class _RecordingPublisher:
            def __init__(self) -> None:
                self.calls: list[dict] = []

            def publish_json(self, topic, payload, key=None):
                self.calls.append({"topic": topic, "payload": payload})

        publisher = _RecordingPublisher()
        handle_partial_completion(db, search_id, publisher=publisher, timeout_seconds=300)  # type: ignore[arg-type]

        # Exactly one event went out, marked as a partial completion.
        assert len(publisher.calls) == 1
        payload = publisher.calls[0]["payload"]
        assert payload["event_type"] == "SEARCH_COMPLETED"
        assert payload["details"]["partial"] is True
        assert payload["details"]["timeout_seconds"] == 300
