"""Unit tests for :mod:`src.orchestration.service` (issue #21)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import fakeredis
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import AuditLog, Inquiry, Search, User
from src.orchestration.rate_limiter import (
    ConcurrencyRateLimiter,
    RateLimitExceeded,
)
from src.orchestration.service import (
    UnknownInquiryError,
    start_search,
)

_VALID_CPF = "11144477735"
_VALID_INQUIRY = "0001-2026.0001.12345.0001"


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
def limiter() -> ConcurrencyRateLimiter:
    return ConcurrencyRateLimiter(
        client=fakeredis.FakeRedis(decode_responses=True),
        max_concurrent=10,
    )


def _make_user(db: Session, *, role: str = "INVESTIGATOR", email: str = "agent@example.com") -> User:
    user = User(
        name="Agent",
        email=email,
        password_hash="placeholder",
        role=role,
        status="active",
    )
    db.add(user)
    db.flush()
    return user


def _make_inquiry(db: Session, *, code: str = _VALID_INQUIRY) -> Inquiry:
    inquiry = Inquiry(code=code)
    db.add(inquiry)
    db.flush()
    return inquiry


class _RecordingDispatcher:
    """Captures Celery dispatch calls so tests can assert ordering."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, payload: dict[str, Any]) -> None:
        self.calls.append(payload)


@pytest.mark.unit
class TestStartSearch:
    def test_creates_search_and_returns_id(self, db: Session, limiter: ConcurrencyRateLimiter):
        user = _make_user(db)
        _make_inquiry(db)
        dispatcher = _RecordingDispatcher()

        search_id, in_flight = start_search(
            db,
            user=user,
            cpf=_VALID_CPF,
            inquiry_number=_VALID_INQUIRY,
            criterios=[],
            rate_limiter=limiter,
            dispatcher=dispatcher,
        )
        assert search_id > 0
        assert in_flight == 1
        # Search row exists with status='dispatched'.
        search = db.get(Search, search_id)
        assert search is not None
        assert search.status == "dispatched"
        assert search.created_by == user.id

    def test_audit_row_written_before_dispatch(self, db: Session, limiter: ConcurrencyRateLimiter):
        """#21 acceptance: 'Audit log entry written BEFORE Celery tasks
        dispatched.' We verify by ordering the dispatcher call against
        the audit row's existence at dispatch time."""
        user = _make_user(db)
        _make_inquiry(db)

        seen_audit_count: list[int] = []

        def dispatcher(_payload: dict[str, Any]) -> None:
            # When dispatcher fires, the audit row already exists.
            count = db.execute(select(AuditLog).where(AuditLog.action == "search.orchestrate.dispatch")).all()
            seen_audit_count.append(len(count))

        start_search(
            db,
            user=user,
            cpf=_VALID_CPF,
            inquiry_number=_VALID_INQUIRY,
            criterios=[],
            rate_limiter=limiter,
            dispatcher=dispatcher,
            ip="192.0.2.1",
            user_agent="pytest/1.0",
        )

        # Dispatcher saw the audit row already in place when it fired.
        assert seen_audit_count == [1]

    def test_audit_row_does_not_log_full_cpf(self, db: Session, limiter: ConcurrencyRateLimiter):
        user = _make_user(db)
        _make_inquiry(db)
        start_search(
            db,
            user=user,
            cpf=_VALID_CPF,
            inquiry_number=_VALID_INQUIRY,
            criterios=[],
            rate_limiter=limiter,
        )
        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "search.orchestrate.dispatch")).scalars())
        assert len(rows) == 1
        # LGPD: full CPF must not appear in audit logs. Only the last 4
        # digits — enough for forensic correlation, not enough to leak.
        assert _VALID_CPF not in str(rows[0].payload)
        assert rows[0].payload["cpf_last_4"] == _VALID_CPF[-4:]

    def test_unknown_inquiry_raises_and_releases_slot(self, db: Session, limiter: ConcurrencyRateLimiter):
        user = _make_user(db)
        # No inquiry exists for the validated number.
        with pytest.raises(UnknownInquiryError):
            start_search(
                db,
                user=user,
                cpf=_VALID_CPF,
                inquiry_number=_VALID_INQUIRY,
                criterios=[],
                rate_limiter=limiter,
            )
        # Slot was released so the user can retry.
        assert limiter.in_flight(user_id=user.id) == 0

    def test_dispatch_failure_does_not_leak_rate_limit_slot(self, db: Session, limiter: ConcurrencyRateLimiter):
        user = _make_user(db)
        _make_inquiry(db)

        def boom(_payload: dict[str, Any]) -> None:
            # Dispatch failures are caught inside start_search (logged,
            # the search row stays). Slot is NOT auto-released because
            # the search did land — PR 4 watchdog handles cleanup.
            raise RuntimeError("celery broker down")

        # The orchestrator catches dispatcher exceptions internally
        # (logged) so the call returns normally with a search_id.
        search_id, in_flight = start_search(
            db,
            user=user,
            cpf=_VALID_CPF,
            inquiry_number=_VALID_INQUIRY,
            criterios=[],
            rate_limiter=limiter,
            dispatcher=boom,
        )
        assert search_id > 0
        assert in_flight == 1

    def test_eleventh_concurrent_search_raises(self, db: Session, limiter: ConcurrencyRateLimiter):
        user = _make_user(db)
        _make_inquiry(db)
        for i in range(10):
            _make_inquiry(db, code=f"0001-2026.0001.99{i:03d}.0001")
            start_search(
                db,
                user=user,
                cpf=_VALID_CPF,
                inquiry_number=f"0001-2026.0001.99{i:03d}.0001",
                criterios=[],
                rate_limiter=limiter,
            )
        # 11th search exceeds the cap.
        _make_inquiry(db, code="0001-2026.0001.99999.0001")
        with pytest.raises(RateLimitExceeded):
            start_search(
                db,
                user=user,
                cpf=_VALID_CPF,
                inquiry_number="0001-2026.0001.99999.0001",
                criterios=[],
                rate_limiter=limiter,
            )

    def test_supervisor_is_not_rate_limited(self, db: Session, limiter: ConcurrencyRateLimiter):
        user = _make_user(db, role="SUPERVISOR", email="boss@example.com")
        # Burn 20 inquiries; supervisor sails past the cap.
        for i in range(20):
            _make_inquiry(db, code=f"0001-2026.0001.{i:05d}.0001")
            search_id, in_flight = start_search(
                db,
                user=user,
                cpf=_VALID_CPF,
                inquiry_number=f"0001-2026.0001.{i:05d}.0001",
                criterios=[],
                rate_limiter=limiter,
            )
            assert search_id > 0
            assert in_flight == 0  # uncapped → 0 surfaces to caller

    def test_publishes_search_started_when_publisher_provided(self, db: Session, limiter: ConcurrencyRateLimiter):
        user = _make_user(db)
        _make_inquiry(db)

        class _RecordingPublisher:
            def __init__(self) -> None:
                self.calls: list[dict[str, Any]] = []

            def publish_json(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None:
                self.calls.append({"topic": topic, "payload": payload})

        publisher = _RecordingPublisher()
        start_search(
            db,
            user=user,
            cpf=_VALID_CPF,
            inquiry_number=_VALID_INQUIRY,
            criterios=[],
            rate_limiter=limiter,
            publisher=publisher,  # type: ignore[arg-type]
        )
        assert len(publisher.calls) == 1
        assert publisher.calls[0]["payload"]["event_type"] == "SEARCH_STARTED"

    def test_dispatcher_receives_scraper_result_shape(self, db: Session, limiter: ConcurrencyRateLimiter):
        """The orchestrator hands the existing ETL chain a payload that
        looks like a ``ScraperResult``. Pin the keys so future ETL
        contract changes break loudly."""
        user = _make_user(db)
        _make_inquiry(db)
        dispatcher = _RecordingDispatcher()

        start_search(
            db,
            user=user,
            cpf=_VALID_CPF,
            inquiry_number=_VALID_INQUIRY,
            criterios=[{"criterion_type": "email", "criterion_value": "x@y.com"}],
            rate_limiter=limiter,
            dispatcher=dispatcher,
        )
        assert len(dispatcher.calls) == 1
        payload = dispatcher.calls[0]
        assert "search_id" in payload
        assert "inquiry_id" in payload
        assert "source" in payload
        assert "media" in payload
        assert payload["raw_payload"]["cpf"] == _VALID_CPF

    def test_creates_search_when_cpf_is_none(self, db: Session, limiter: ConcurrencyRateLimiter):
        """Issues #14/#63/#64 — cpf is optional at the service boundary;
        the schema's at-least-one rule is the upstream guard."""
        user = _make_user(db)
        _make_inquiry(db)
        dispatcher = _RecordingDispatcher()

        search_id, _ = start_search(
            db,
            user=user,
            cpf=None,
            inquiry_number=_VALID_INQUIRY,
            criterios=[{"criterion_type": "name", "criterion_value": "Joana"}],
            rate_limiter=limiter,
            dispatcher=dispatcher,
        )
        assert search_id > 0
        # Dispatcher payload omits the CPF key entirely (workers branch
        # on key presence rather than a sentinel value).
        assert "cpf" not in dispatcher.calls[0]["raw_payload"]
        # Audit row must NOT carry cpf_last_4 when CPF is absent —
        # otherwise the trail would log a meaningless or fabricated value.
        from database.models import AuditLog  # noqa: PLC0415

        audit_rows = db.query(AuditLog).filter(AuditLog.action == "search.orchestrate.dispatch").all()
        assert len(audit_rows) == 1
        assert "cpf_last_4" not in (audit_rows[0].payload or {})
