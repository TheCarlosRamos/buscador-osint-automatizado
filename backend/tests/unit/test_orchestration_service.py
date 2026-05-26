"""Unit tests for :mod:`src.orchestration.service` (issue #21)."""

from __future__ import annotations

import json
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
from src.orchestration.service import get_search_results, start_search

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
class TestGetSearchResults:
    def test_includes_source_counts_from_redis_worker_status(self, db: Session):
        user = _make_user(db)
        inquiry = _make_inquiry(db)
        search = Search(
            inquiry_id=inquiry.id,
            query="name=Joana",
            status="completed",
            created_by=user.id,
        )
        db.add(search)
        db.flush()

        redis_client = fakeredis.FakeRedis(decode_responses=True)
        redis_client.set(
            f"task:{search.id}:status:dodf",
            json.dumps(
                {
                    "status": "SUCCESS",
                    "result_count": 8,
                    "task_id": "task-1",
                }
            ),
        )

        payload = get_search_results(db, search.id, redis_client=redis_client)

        assert payload["fontes"] == [
            {
                "nome": "dodf",
                "name": "dodf",
                "status": "success",
                "total": 8,
                "resultados": [],
            }
        ]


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
        """Issue #21 + #197 — SEARCH_STARTED always fires; without any
        registered scraper Sources the empty-fan-out path (added by
        #197) also publishes SEARCH_COMPLETED so SSE subscribers don't
        hang waiting for events that will never come."""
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
        events = [c["payload"]["event_type"] for c in publisher.calls]
        assert events == ["SEARCH_STARTED", "SEARCH_COMPLETED"]
        completed = publisher.calls[-1]["payload"]
        assert completed["details"]["reason"] == "no_plugins_matched"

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


def _make_source(
    db: Session,
    *,
    name: str,
    supports: list[str],
    requires_role: str = "INVESTIGATOR",
    needs_browser: bool = False,
    requires_residential_proxy: bool = False,
    priority: int = 0,
):
    from database.models import Source  # noqa: PLC0415

    s = Source(
        name=name,
        type="engine",
        is_active=True,
        priority=priority,
        health_status="ACTIVE",
        supports=list(supports),
        requires_role=requires_role,
        needs_browser=needs_browser,
        requires_residential_proxy=requires_residential_proxy,
    )
    db.add(s)
    db.flush()
    return s


@pytest.mark.unit
class TestStartSearchFanOut:
    """Issue #197 — orchestration fan-out over the Source-table-driven
    plugin registry. The legacy ``dispatcher=callable`` injection seam
    is preserved for the existing tests above; this class exercises the
    new ``dispatcher=None`` production path."""

    def test_fanout_dispatches_per_matching_source(
        self,
        db: Session,
        limiter: ConcurrencyRateLimiter,
        monkeypatch: pytest.MonkeyPatch,
    ):
        from database.models import AuditLog as _AuditLog  # noqa: PLC0415

        user = _make_user(db)
        inquiry = _make_inquiry(db)
        _make_source(db, name="alpha", supports=["NAME"])
        _make_source(db, name="beta", supports=["NAME"], priority=10)
        _make_source(db, name="gamma_email", supports=["EMAIL"])  # wrong intent

        sent: list[tuple[str, list[Any], str | None]] = []

        class _FakeCelery:
            def send_task(
                self,
                name: str,
                args: list[Any],
                queue: str | None = None,
                countdown: float = 0.0,
            ) -> None:
                sent.append((name, args, queue, countdown))

        from src.orchestration import service as orch_mod  # noqa: PLC0415

        monkeypatch.setattr(orch_mod, "_fanout_stagger_seconds", lambda: 0.0)
        from src.core import celery_app as celery_mod  # noqa: PLC0415

        monkeypatch.setattr(celery_mod, "app", _FakeCelery())

        start_search(
            db,
            user=user,
            cpf=None,
            inquiry_number=_VALID_INQUIRY,
            criterios=[{"criterion_type": "name", "criterion_value": "Joana"}],
            rate_limiter=limiter,
        )

        # Exactly one send_task per matching source — gamma_email is
        # filtered out because intent_type=NAME is not in its supports.
        plugin_names = sorted(args[0] for _, args, _, _ in sent)
        assert plugin_names == ["alpha", "beta"]
        # Higher-priority source dispatches first (priority DESC ordering).
        first_plugin = sent[0][1][0]
        assert first_plugin == "beta"
        assert all(args[1]["inquiry_id"] == inquiry.id for _, args, _, _ in sent)
        # Per-plugin audit row written per dispatch.
        dispatched = db.query(_AuditLog).filter(_AuditLog.action == "search.scraper_dispatched").all()
        assert sorted(row.payload["plugin_name"] for row in dispatched) == ["alpha", "beta"]

    def test_fanout_drops_supervisor_only_sources_for_investigator(
        self,
        db: Session,
        limiter: ConcurrencyRateLimiter,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """LGPD warrant gate: a SUPERVISOR-only plugin (e.g., a
        CPF-capable one) must never dispatch for an INVESTIGATOR
        caller. The Source row stays in the catalogue; the orchestrator
        filters it out at fan-out time."""
        user = _make_user(db, role="INVESTIGATOR")
        _make_inquiry(db)
        _make_source(db, name="public_name_lookup", supports=["CPF"])
        _make_source(db, name="cpf_warrant_only", supports=["CPF"], requires_role="SUPERVISOR")

        sent: list[tuple[str, list[Any], str | None]] = []

        class _FakeCelery:
            def send_task(
                self,
                name: str,
                args: list[Any],
                queue: str | None = None,
                countdown: float = 0.0,
            ) -> None:
                sent.append((name, args, queue, countdown))

        from src.core import celery_app as celery_mod  # noqa: PLC0415
        from src.orchestration import service as orch_mod  # noqa: PLC0415

        monkeypatch.setattr(orch_mod, "_fanout_stagger_seconds", lambda: 0.0)
        monkeypatch.setattr(celery_mod, "app", _FakeCelery())

        start_search(
            db,
            user=user,
            cpf=_VALID_CPF,
            inquiry_number=_VALID_INQUIRY,
            criterios=[],
            rate_limiter=limiter,
        )

        plugin_names = [args[0] for _, args, _, _ in sent]
        assert plugin_names == ["public_name_lookup"]
        assert "cpf_warrant_only" not in plugin_names

    def test_fanout_routes_browser_plugins_to_scrapers_headed_queue(
        self,
        db: Session,
        limiter: ConcurrencyRateLimiter,
        monkeypatch: pytest.MonkeyPatch,
    ):
        user = _make_user(db)
        _make_inquiry(db)
        _make_source(db, name="cli_plugin", supports=["NAME"])
        _make_source(db, name="browser_plugin", supports=["NAME"], needs_browser=True)

        sent: list[tuple[str, list[Any], str | None]] = []

        class _FakeCelery:
            def send_task(
                self,
                name: str,
                args: list[Any],
                queue: str | None = None,
                countdown: float = 0.0,
            ) -> None:
                sent.append((name, args, queue, countdown))

        from src.core import celery_app as celery_mod  # noqa: PLC0415
        from src.orchestration import service as orch_mod  # noqa: PLC0415

        monkeypatch.setattr(orch_mod, "_fanout_stagger_seconds", lambda: 0.0)
        monkeypatch.setattr(celery_mod, "app", _FakeCelery())

        start_search(
            db,
            user=user,
            cpf=None,
            inquiry_number=_VALID_INQUIRY,
            criterios=[{"criterion_type": "name", "criterion_value": "Joana"}],
            rate_limiter=limiter,
        )

        # CLI plugin → ``scrapers``; browser plugin → ``scrapers-headed``.
        queues = {args[0]: queue for _, args, queue, _ in sent}
        assert queues == {"cli_plugin": "scrapers", "browser_plugin": "scrapers-headed"}

    def test_empty_fanout_completes_search_cleanly(
        self,
        db: Session,
        limiter: ConcurrencyRateLimiter,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """No matching Sources -> the orchestrator flips the search to
        ``completed`` (not a new ``completed_empty`` enum value) and
        writes a ``search.no_plugins_matched`` audit row so the SSE
        consumer + dashboard see a clean terminal state."""
        from database.models import AuditLog as _AuditLog  # noqa: PLC0415

        user = _make_user(db)
        _make_inquiry(db)
        # No sources seeded — empty fan-out.

        class _FakeCelery:
            def send_task(self, *args: Any, **kwargs: Any) -> None:
                raise AssertionError("send_task must not fire on empty fan-out")

        from src.core import celery_app as celery_mod  # noqa: PLC0415

        monkeypatch.setattr(celery_mod, "app", _FakeCelery())

        search_id, _ = start_search(
            db,
            user=user,
            cpf=None,
            inquiry_number=_VALID_INQUIRY,
            criterios=[{"criterion_type": "name", "criterion_value": "Joana"}],
            rate_limiter=limiter,
        )

        search = db.get(Search, search_id)
        assert search is not None
        assert search.status == "completed"
        no_match = db.query(_AuditLog).filter(_AuditLog.action == "search.no_plugins_matched").all()
        assert len(no_match) == 1
        # #229 multi-criterion: payload now carries every intent the
        # search asked for so an operator can see which intent types
        # had no matching plugin (here just NAME).
        assert no_match[0].payload["intent_types"] == ["NAME"]

    def test_multi_criterion_dispatches_per_criterion(
        self,
        db: Session,
        limiter: ConcurrencyRateLimiter,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Issue #229 — a search with multiple criteria fans out per
        criterion. NAME-only and EMAIL-only plugins each get one task
        for the criterion they support; a NAME-supporting plugin
        doesn't see the EMAIL criterion."""
        from database.models import AuditLog as _AuditLog  # noqa: PLC0415

        user = _make_user(db)
        _make_inquiry(db)
        _make_source(db, name="name_alpha", supports=["NAME"])
        _make_source(db, name="name_beta", supports=["NAME"])
        _make_source(db, name="email_only", supports=["EMAIL"])

        sent: list[tuple[str, list[Any], str | None, float]] = []

        class _FakeCelery:
            def send_task(
                self,
                name: str,
                args: list[Any],
                queue: str | None = None,
                countdown: float = 0.0,
            ) -> None:
                sent.append((name, args, queue, countdown))

        from src.core import celery_app as celery_mod  # noqa: PLC0415
        from src.orchestration import service as orch_mod  # noqa: PLC0415

        monkeypatch.setattr(orch_mod, "_fanout_stagger_seconds", lambda: 0.0)
        monkeypatch.setattr(celery_mod, "app", _FakeCelery())

        start_search(
            db,
            user=user,
            cpf=None,
            inquiry_number=_VALID_INQUIRY,
            criterios=[
                {"criterion_type": "name", "criterion_value": "Joana"},
                {"criterion_type": "email", "criterion_value": "j@example.com"},
            ],
            rate_limiter=limiter,
        )

        # 2 NAME plugins + 1 EMAIL plugin = 3 dispatches total.
        plugin_names = sorted(args[0] for _, args, _, _ in sent)
        assert plugin_names == ["email_only", "name_alpha", "name_beta"]
        # Each task carries the right intent value.
        intents = {args[0]: args[1] for _, args, _, _ in sent}
        assert intents["name_alpha"]["type"] == "NAME"
        assert intents["name_alpha"]["value"] == "Joana"
        assert intents["email_only"]["type"] == "EMAIL"
        assert intents["email_only"]["value"] == "j@example.com"
        # Audit row per dispatch with the matching intent_type.
        dispatched = db.query(_AuditLog).filter(_AuditLog.action == "search.scraper_dispatched").all()
        intent_by_plugin = {row.payload["plugin_name"]: row.payload["intent_type"] for row in dispatched}
        assert intent_by_plugin == {
            "name_alpha": "NAME",
            "name_beta": "NAME",
            "email_only": "EMAIL",
        }

    def test_multi_criterion_plugin_matching_two_intents_gets_two_tasks(
        self,
        db: Session,
        limiter: ConcurrencyRateLimiter,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """A plugin that supports both NAME and EMAIL receives one task
        per matching criterion (different intent values per task) — the
        worker handles each as a separate scrape because intent values
        carry different content."""
        user = _make_user(db)
        _make_inquiry(db)
        _make_source(db, name="multi", supports=["NAME", "EMAIL"])

        sent: list[tuple[str, list[Any], str | None, float]] = []

        class _FakeCelery:
            def send_task(
                self,
                name: str,
                args: list[Any],
                queue: str | None = None,
                countdown: float = 0.0,
            ) -> None:
                sent.append((name, args, queue, countdown))

        from src.core import celery_app as celery_mod  # noqa: PLC0415
        from src.orchestration import service as orch_mod  # noqa: PLC0415

        monkeypatch.setattr(orch_mod, "_fanout_stagger_seconds", lambda: 0.0)
        monkeypatch.setattr(celery_mod, "app", _FakeCelery())

        start_search(
            db,
            user=user,
            cpf=None,
            inquiry_number=_VALID_INQUIRY,
            criterios=[
                {"criterion_type": "name", "criterion_value": "Joana"},
                {"criterion_type": "email", "criterion_value": "j@example.com"},
            ],
            rate_limiter=limiter,
        )

        # Two send_tasks for the same plugin, one per intent.
        plugin_intents = sorted((args[0], args[1]["type"]) for _, args, _, _ in sent)
        assert plugin_intents == [("multi", "EMAIL"), ("multi", "NAME")]

    def test_fanout_uses_celery_countdown_for_stagger(
        self,
        db: Session,
        limiter: ConcurrencyRateLimiter,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Issue #230 — stagger via Celery ``countdown`` instead of
        blocking ``time.sleep``. With three matching plugins and a
        stagger of 0.1s, countdowns should be 0.0, 0.1, 0.2."""
        user = _make_user(db)
        _make_inquiry(db)
        _make_source(db, name="alpha", supports=["NAME"], priority=30)
        _make_source(db, name="beta", supports=["NAME"], priority=20)
        _make_source(db, name="gamma", supports=["NAME"], priority=10)

        sent: list[tuple[str, list[Any], str | None, float]] = []

        class _FakeCelery:
            def send_task(
                self,
                name: str,
                args: list[Any],
                queue: str | None = None,
                countdown: float = 0.0,
            ) -> None:
                sent.append((name, args, queue, countdown))

        # Sentinel — guarantees the test fails loudly if any production
        # path falls back to the old time.sleep behaviour.
        sleep_calls: list[float] = []

        def _no_sleep(secs: float) -> None:
            sleep_calls.append(secs)

        import time

        from src.core import celery_app as celery_mod  # noqa: PLC0415
        from src.orchestration import service as orch_mod  # noqa: PLC0415

        monkeypatch.setattr(orch_mod, "_fanout_stagger_seconds", lambda: 0.1)
        monkeypatch.setattr(celery_mod, "app", _FakeCelery())
        monkeypatch.setattr(time, "sleep", _no_sleep)

        start_search(
            db,
            user=user,
            cpf=None,
            inquiry_number=_VALID_INQUIRY,
            criterios=[{"criterion_type": "name", "criterion_value": "Joana"}],
            rate_limiter=limiter,
        )

        countdowns = [round(c, 3) for _, _, _, c in sent]
        # Priority-DESC order means alpha (30) → beta (20) → gamma (10).
        plugin_order = [args[0] for _, args, _, _ in sent]
        assert plugin_order == ["alpha", "beta", "gamma"]
        assert countdowns == [0.0, 0.1, 0.2]
        # No time.sleep on the orchestrator path — the broker holds the
        # countdown ETA. Any sleep would be a regression.
        assert sleep_calls == []

    def test_fanout_drops_broken_sources(
        self,
        db: Session,
        limiter: ConcurrencyRateLimiter,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Issue #231 — Sources with ``health_status="BROKEN"`` are
        filtered out; ACTIVE sources for the same intent dispatch
        normally. The dropped source gets a ``search.source_skipped_unhealthy``
        audit row."""
        from database.models import AuditLog as _AuditLog  # noqa: PLC0415

        user = _make_user(db)
        _make_inquiry(db)
        _make_source(db, name="up_plugin", supports=["NAME"])
        broken = _make_source(db, name="down_plugin", supports=["NAME"])
        broken.health_status = "BROKEN"
        db.flush()

        sent: list[tuple[str, list[Any], str | None, float]] = []

        class _FakeCelery:
            def send_task(
                self,
                name: str,
                args: list[Any],
                queue: str | None = None,
                countdown: float = 0.0,
            ) -> None:
                sent.append((name, args, queue, countdown))

        from src.core import celery_app as celery_mod  # noqa: PLC0415
        from src.orchestration import service as orch_mod  # noqa: PLC0415

        monkeypatch.setattr(orch_mod, "_fanout_stagger_seconds", lambda: 0.0)
        monkeypatch.setattr(celery_mod, "app", _FakeCelery())

        start_search(
            db,
            user=user,
            cpf=None,
            inquiry_number=_VALID_INQUIRY,
            criterios=[{"criterion_type": "name", "criterion_value": "Joana"}],
            rate_limiter=limiter,
        )

        # BROKEN plugin never dispatched; ACTIVE plugin did.
        plugin_names = [args[0] for _, args, _, _ in sent]
        assert plugin_names == ["up_plugin"]
        # Audit row recorded the skip with health_status for dashboard
        # grouping.
        skipped = db.query(_AuditLog).filter(_AuditLog.action == "search.source_skipped_unhealthy").all()
        assert len(skipped) == 1
        assert skipped[0].payload["plugin_name"] == "down_plugin"
        assert skipped[0].payload["health_status"] == "BROKEN"
        assert skipped[0].payload["intent_types"] == ["NAME"]

    def test_fanout_drops_degraded_sources_by_default(
        self,
        db: Session,
        limiter: ConcurrencyRateLimiter,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """``DEGRADED`` is dropped by default; setting
        ``ORCH_FANOUT_INCLUDE_DEGRADED=true`` opts the source back in."""
        user = _make_user(db)
        _make_inquiry(db)
        _make_source(db, name="active_plugin", supports=["NAME"])
        degraded = _make_source(db, name="degraded_plugin", supports=["NAME"])
        degraded.health_status = "DEGRADED"
        db.flush()

        sent: list[tuple[str, list[Any], str | None, float]] = []

        class _FakeCelery:
            def send_task(
                self,
                name: str,
                args: list[Any],
                queue: str | None = None,
                countdown: float = 0.0,
            ) -> None:
                sent.append((name, args, queue, countdown))

        from src.core import celery_app as celery_mod  # noqa: PLC0415
        from src.orchestration import service as orch_mod  # noqa: PLC0415

        monkeypatch.setattr(orch_mod, "_fanout_stagger_seconds", lambda: 0.0)
        monkeypatch.setattr(celery_mod, "app", _FakeCelery())
        monkeypatch.delenv("ORCH_FANOUT_INCLUDE_DEGRADED", raising=False)

        start_search(
            db,
            user=user,
            cpf=None,
            inquiry_number=_VALID_INQUIRY,
            criterios=[{"criterion_type": "name", "criterion_value": "Joana"}],
            rate_limiter=limiter,
        )

        # Degraded plugin dropped by default.
        plugin_names = [args[0] for _, args, _, _ in sent]
        assert plugin_names == ["active_plugin"]

        # Opt back in via the env var.
        sent.clear()
        monkeypatch.setenv("ORCH_FANOUT_INCLUDE_DEGRADED", "true")

        start_search(
            db,
            user=_make_user(db, email="other@example.com"),
            cpf=None,
            inquiry_number=_VALID_INQUIRY,
            criterios=[{"criterion_type": "name", "criterion_value": "Joana"}],
            rate_limiter=limiter,
        )

        plugin_names = sorted(args[0] for _, args, _, _ in sent)
        assert plugin_names == ["active_plugin", "degraded_plugin"]

    def test_fanout_skipped_unhealthy_dedupes_per_source(
        self,
        db: Session,
        limiter: ConcurrencyRateLimiter,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """A BROKEN source matching multiple criteria writes ONE audit
        row per (search, source), not one per (search, source,
        criterion). The audit row's ``intent_types`` field records
        every criterion that triggered the skip."""
        from database.models import AuditLog as _AuditLog  # noqa: PLC0415

        user = _make_user(db)
        _make_inquiry(db)
        broken = _make_source(db, name="multi_broken", supports=["NAME", "EMAIL"])
        broken.health_status = "BROKEN"
        db.flush()

        from src.core import celery_app as celery_mod  # noqa: PLC0415
        from src.orchestration import service as orch_mod  # noqa: PLC0415

        monkeypatch.setattr(orch_mod, "_fanout_stagger_seconds", lambda: 0.0)

        class _FakeCelery:
            def send_task(self, *args: Any, **kwargs: Any) -> None:
                pass

        monkeypatch.setattr(celery_mod, "app", _FakeCelery())

        start_search(
            db,
            user=user,
            cpf=None,
            inquiry_number=_VALID_INQUIRY,
            criterios=[
                {"criterion_type": "name", "criterion_value": "Joana"},
                {"criterion_type": "email", "criterion_value": "j@example.com"},
            ],
            rate_limiter=limiter,
        )

        skipped = db.query(_AuditLog).filter(_AuditLog.action == "search.source_skipped_unhealthy").all()
        assert len(skipped) == 1
        assert sorted(skipped[0].payload["intent_types"]) == ["EMAIL", "NAME"]
