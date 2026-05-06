"""Unit tests for :mod:`src.orchestration.service` (issue #21)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import fakeredis
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import AuditLog, Inquiry, Notification, Search, User
from src.orchestration.rate_limiter import (
    ConcurrencyRateLimiter,
    RateLimitExceeded,
)
from src.orchestration.service import start_search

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

    def test_first_reference_creates_inquiry_and_audits_user(self, db: Session, limiter: ConcurrencyRateLimiter):
        """Issue #214 — submitting a never-seen-before inquiry number
        mints the row implicitly, attributes the audit to the user
        (not ``system:investigacao``), and dispatches the search."""
        user = _make_user(db)
        # No inquiry exists yet; the search dispatcher should create it.
        search_id, _ = start_search(
            db,
            user=user,
            cpf=_VALID_CPF,
            inquiry_number=_VALID_INQUIRY,
            criterios=[],
            rate_limiter=limiter,
        )
        assert search_id > 0

        inquiry = db.query(Inquiry).filter(Inquiry.code == _VALID_INQUIRY).one()
        search = db.get(Search, search_id)
        assert search is not None
        assert search.inquiry_id == inquiry.id

        implicit_rows = db.query(AuditLog).filter(AuditLog.action == "inquiry.create_implicit").all()
        assert len(implicit_rows) == 1
        row = implicit_rows[0]
        # ``record_audit`` carries user attribution via the actor column;
        # entity_type / entity_id are the columns it actually writes.
        assert row.actor == f"user:{user.id}"
        assert row.entity_type == "inquiries"
        assert row.entity_id == str(inquiry.id)
        assert row.payload["code"] == _VALID_INQUIRY
        assert row.payload["via"] == "search.orchestrate.dispatch"
        # The dispatch row should also exist alongside the implicit-create row.
        dispatch_rows = db.query(AuditLog).filter(AuditLog.action == "search.orchestrate.dispatch").all()
        assert len(dispatch_rows) == 1

    def test_existing_inquiry_does_not_log_implicit_create_audit(self, db: Session, limiter: ConcurrencyRateLimiter):
        """Happy path: the inquiry already exists, so ``inquiry.create_implicit``
        must NOT be written. Otherwise every search would double-audit."""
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
        implicit_rows = db.query(AuditLog).filter(AuditLog.action == "inquiry.create_implicit").all()
        assert implicit_rows == []

    def test_concurrent_implicit_create_loses_to_unique_constraint(self, db: Session, limiter: ConcurrencyRateLimiter):
        """Race guard: when a parallel dispatcher already inserted the
        Inquiry row in the same code, the savepoint catches the
        IntegrityError and we re-fetch — no double audit, no propagated
        constraint error."""
        user = _make_user(db)
        # Pre-insert (via direct add) what a "concurrent" caller would
        # have written before this dispatcher reaches its insert. The
        # SAVEPOINT path inside ``start_search`` should detect the
        # duplicate and fall back to the lookup branch.
        existing = Inquiry(code=_VALID_INQUIRY)
        db.add(existing)
        db.commit()

        search_id, _ = start_search(
            db,
            user=user,
            cpf=_VALID_CPF,
            inquiry_number=_VALID_INQUIRY,
            criterios=[],
            rate_limiter=limiter,
        )
        assert search_id > 0

        # Only one Inquiry row exists, and it's the pre-inserted one.
        inquiries = db.query(Inquiry).filter(Inquiry.code == _VALID_INQUIRY).all()
        assert len(inquiries) == 1
        assert inquiries[0].id == existing.id

        # No implicit-create audit row — we found, didn't create.
        implicit_rows = db.query(AuditLog).filter(AuditLog.action == "inquiry.create_implicit").all()
        assert implicit_rows == []

    def test_implicit_create_queues_email_notification(self, db: Session, limiter: ConcurrencyRateLimiter):
        """Issue #215 — the implicit-create branch must enqueue a
        confirmation email so the investigator has a paper trail on
        their side. The Beat dispatcher (#215) drains the row
        asynchronously; here we only verify the row was queued."""
        user = _make_user(db)

        start_search(
            db,
            user=user,
            cpf=_VALID_CPF,
            inquiry_number=_VALID_INQUIRY,
            criterios=[],
            rate_limiter=limiter,
        )

        rows = db.query(Notification).filter(Notification.recipient_user_id == user.id).all()
        assert len(rows) == 1
        notif = rows[0]
        assert notif.notification_type == "email"
        assert notif.status == "pending"
        assert _VALID_INQUIRY in notif.subject
        assert _VALID_INQUIRY in notif.body
        # LGPD: full CPF must NOT appear in the body or subject.
        assert _VALID_CPF not in notif.body
        assert _VALID_CPF not in notif.subject

    def test_existing_inquiry_does_not_queue_email_notification(self, db: Session, limiter: ConcurrencyRateLimiter):
        """Search dispatches against an inquiry that already exists
        must NOT enqueue an email — otherwise every single search
        would spam the investigator's inbox."""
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

        rows = db.query(Notification).all()
        assert rows == []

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
