"""Unit tests for :mod:`src.queue.restamp_tasks` (issue #68).

Stubs: SessionLocal, ``timestamp_signature`` (avoid network), and the Wazuh
emitter so its alert side-effect is observable. Uses an in-memory SQLite
session that mirrors the in-prod schema via ``Base.metadata.create_all``.
"""

from __future__ import annotations

import base64
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import Evidence, Inquiry, Search, User
from src.queue import restamp_tasks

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


@pytest.fixture
def stub_session(monkeypatch: pytest.MonkeyPatch, db: Session):
    """Hijack ``SessionLocal()`` inside the task module so the in-memory
    fixture's session is what the task sees."""

    class _NoCloseProxy:
        def __init__(self, target: Session) -> None:
            self._target = target

        def __getattr__(self, name: str):
            return getattr(self._target, name)

        def close(self) -> None:
            pass

    monkeypatch.setattr(restamp_tasks, "SessionLocal", lambda: _NoCloseProxy(db))
    return db


@pytest.fixture
def captured_wazuh(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Capture every ``WazuhEmitter().emit_tsa_cert_expiring(...)`` call."""
    calls: list[dict] = []

    class _FakeEmitter:
        def emit_tsa_cert_expiring(self, **kwargs) -> None:
            calls.append(kwargs)

    monkeypatch.setattr(restamp_tasks, "WazuhEmitter", _FakeEmitter)
    return calls


def _seed_search(db: Session) -> Search:
    user = User(
        name="A",
        email="a@example.com",
        password_hash="x",
        role="INVESTIGATOR",
        status="active",
    )
    db.add(user)
    db.flush()
    inquiry = Inquiry(code="INQ-RESTAMP-1")
    db.add(inquiry)
    db.flush()
    search = Search(inquiry_id=inquiry.id, query="*", status="completed", created_by=user.id)
    db.add(search)
    db.flush()
    return search


def _make_evidence(db: Session, search_id: int, *, not_after: datetime | None, sha256: str) -> Evidence:
    ev = Evidence(
        search_id=search_id,
        source="test",
        source_url="http://x",
        storage_path=f"buscas/{search_id}/{sha256[:8]}.bin",
        sha256=sha256,
        content_type="application/octet-stream",
        tsa_token=base64.b64encode(b"original-tsr-bytes").decode("ascii"),
        tsa_cert_serial="abc123",
        tsa_cert_issuer="CN=FakeTSA",
        tsa_cert_not_after=not_after,
        tsa_url_used="https://tsa.example/tsr",
    )
    db.add(ev)
    db.flush()
    return ev


class TestMonitorTsaCertExpiry:
    def test_no_alert_when_no_evidence_near_expiry(
        self,
        stub_session: Session,
        captured_wazuh: list[dict],
    ) -> None:
        search = _seed_search(stub_session)
        # Far-future expiry: 5 years out.
        far_future = datetime.now(UTC) + timedelta(days=365 * 5)
        _make_evidence(stub_session, search.id, not_after=far_future, sha256="a" * 64)

        result = restamp_tasks.monitor_tsa_cert_expiry()

        assert result["affected_count"] == 0
        assert captured_wazuh == []

    def test_alerts_with_earliest_expiry_when_in_window(
        self,
        stub_session: Session,
        captured_wazuh: list[dict],
    ) -> None:
        search = _seed_search(stub_session)
        # Three evidences, two near expiry (60 days, 90 days) and one far.
        soon = datetime.now(UTC) + timedelta(days=60)
        sooner = datetime.now(UTC) + timedelta(days=30)
        far = datetime.now(UTC) + timedelta(days=365 * 5)
        _make_evidence(stub_session, search.id, not_after=soon, sha256="a" * 64)
        ev_soonest = _make_evidence(stub_session, search.id, not_after=sooner, sha256="b" * 64)
        _make_evidence(stub_session, search.id, not_after=far, sha256="c" * 64)

        result = restamp_tasks.monitor_tsa_cert_expiry()

        assert result["affected_count"] == 2
        # Affected ids must include the two near-expiry, ordered earliest first.
        assert result["affected_ids"][0] == ev_soonest.id

        assert len(captured_wazuh) == 1
        emitted = captured_wazuh[0]
        assert emitted["affected_count"] == 2
        # earliest_not_after carries the earliest one, regardless of insertion
        # order. SQLite strips tz from DateTime(timezone=True) on read; compare
        # naive form to keep the test SQLite-friendly. Postgres preserves tz.
        emitted_naive = emitted["earliest_not_after"].replace(tzinfo=None)
        expected_naive = ev_soonest.tsa_cert_not_after.replace(tzinfo=None)
        assert emitted_naive == expected_naive

    def test_excludes_evidences_with_null_not_after(
        self,
        stub_session: Session,
        captured_wazuh: list[dict],
    ) -> None:
        # Mock-TSR-stamped evidences (dev/test) have NULL ``tsa_cert_not_after``
        # — they must NOT contribute to the warning count.
        search = _seed_search(stub_session)
        _make_evidence(stub_session, search.id, not_after=None, sha256="a" * 64)

        result = restamp_tasks.monitor_tsa_cert_expiry()

        assert result["affected_count"] == 0
        assert captured_wazuh == []

    def test_excludes_evidences_already_restamped(
        self,
        stub_session: Session,
        captured_wazuh: list[dict],
    ) -> None:
        # An original whose child re-stamp row exists must be excluded
        # from the next warning cycle so the alert doesn't keep firing
        # after operations have done their job.
        search = _seed_search(stub_session)
        soon = datetime.now(UTC) + timedelta(days=30)
        original = _make_evidence(stub_session, search.id, not_after=soon, sha256="a" * 64)
        # The child row carries the new metadata (which may itself land
        # within the warning window — that's fine, it's about the *new*
        # cert, not the old one) and ``verification_status='RESTAMPED'``.
        child = Evidence(
            search_id=search.id,
            source="test",
            source_url="http://x",
            storage_path=original.storage_path,
            sha256=original.sha256,
            content_type=original.content_type,
            tsa_token="re-stamped-token-base64",
            tsa_cert_serial="newserial",
            tsa_cert_not_after=datetime.now(UTC) + timedelta(days=400),
            verification_status="RESTAMPED",
            parent_evidence_id=original.id,
        )
        stub_session.add(child)
        stub_session.flush()

        result = restamp_tasks.monitor_tsa_cert_expiry()

        assert result["affected_count"] == 0


class TestRestampEvidenceBatch:
    def test_creates_child_with_parent_link_and_new_metadata(
        self,
        stub_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Stub timestamp_signature to return a deterministic blob and stub the
        # cert extractor to return a known metadata trio so we can pin the
        # values flowing onto the child row.
        new_tsr_bytes = b"new-tsr-blob"
        new_not_after = datetime(2030, 6, 1, tzinfo=UTC)

        from src.icp.tsa_cert import TsaCertMetadata

        monkeypatch.setattr(restamp_tasks, "timestamp_signature", lambda _b: new_tsr_bytes)
        monkeypatch.setattr(
            restamp_tasks,
            "extract_tsa_cert_metadata",
            lambda _b: TsaCertMetadata(
                serial="newhex42",
                issuer="CN=NewTSA",
                not_after=new_not_after,
            ),
        )

        search = _seed_search(stub_session)
        original = _make_evidence(
            stub_session,
            search.id,
            not_after=datetime.now(UTC) + timedelta(days=30),
            sha256="a" * 64,
        )

        result = restamp_tasks.restamp_evidence_batch([original.id])

        assert len(result["successes"]) == 1
        assert result["failures"] == []
        child_id = result["successes"][0]["child_id"]

        child = stub_session.get(Evidence, child_id)
        assert child is not None
        assert child.parent_evidence_id == original.id
        assert child.sha256 == original.sha256
        assert child.storage_path == original.storage_path
        # Cert metadata refreshed. SQLite strips tz on round-trip; compare
        # naive form so the test stays SQLite-friendly.
        assert child.tsa_cert_serial == "newhex42"
        assert child.tsa_cert_issuer == "CN=NewTSA"
        assert child.tsa_cert_not_after.replace(tzinfo=None) == new_not_after.replace(tzinfo=None)
        # Token now base64 of the new TSR.
        assert base64.b64decode(child.tsa_token) == new_tsr_bytes
        assert child.verification_status == "RESTAMPED"

        # Original row must not have been mutated.
        original_refetched = stub_session.get(Evidence, original.id)
        assert original_refetched is not None
        assert original_refetched.tsa_cert_serial == "abc123"

    def test_records_audit_for_each_restamp(
        self,
        stub_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from src.icp.tsa_cert import TsaCertMetadata

        monkeypatch.setattr(restamp_tasks, "timestamp_signature", lambda _b: b"x")
        monkeypatch.setattr(
            restamp_tasks,
            "extract_tsa_cert_metadata",
            lambda _b: TsaCertMetadata(serial="s", issuer="i", not_after=datetime.now(UTC)),
        )

        search = _seed_search(stub_session)
        original = _make_evidence(
            stub_session, search.id, not_after=datetime.now(UTC) + timedelta(days=30), sha256="a" * 64
        )

        restamp_tasks.restamp_evidence_batch([original.id])

        from database.models import AuditLog

        audit = stub_session.query(AuditLog).filter(AuditLog.action == "evidence.restamp").first()
        assert audit is not None
        assert audit.actor == "system:restamp"
        assert audit.payload["original_evidence_id"] == original.id
        assert audit.payload["new_cert_serial"] == "s"

    def test_failure_does_not_abort_remaining_ids(
        self,
        stub_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Mix of one missing id and one valid id. The valid id should
        # still re-stamp; the missing id surfaces in ``failures``.
        from src.icp.tsa_cert import TsaCertMetadata

        monkeypatch.setattr(restamp_tasks, "timestamp_signature", lambda _b: b"x")
        monkeypatch.setattr(
            restamp_tasks,
            "extract_tsa_cert_metadata",
            lambda _b: TsaCertMetadata(serial="s", issuer="i", not_after=datetime.now(UTC)),
        )

        search = _seed_search(stub_session)
        valid = _make_evidence(
            stub_session, search.id, not_after=datetime.now(UTC) + timedelta(days=30), sha256="a" * 64
        )

        result = restamp_tasks.restamp_evidence_batch([valid.id, 99999])

        assert len(result["successes"]) == 1
        assert result["successes"][0]["original_id"] == valid.id
        assert len(result["failures"]) == 1
        assert result["failures"][0]["original_id"] == 99999
        assert "not_found" in result["failures"][0]["error"]

    def test_skips_evidence_with_no_tsa_token(
        self,
        stub_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Evidence may exist without a tsa_token (e.g. mid-migration row).
        # ``restamp_one`` must not call ``timestamp_signature`` with empty
        # input — it must surface a typed failure instead.
        called = []
        monkeypatch.setattr(restamp_tasks, "timestamp_signature", lambda b: called.append(b) or b"x")

        search = _seed_search(stub_session)
        ev = Evidence(
            search_id=search.id,
            source="test",
            source_url="http://x",
            storage_path="x",
            sha256="a" * 64,
            content_type="application/octet-stream",
            tsa_token=None,
        )
        stub_session.add(ev)
        stub_session.flush()

        result = restamp_tasks.restamp_evidence_batch([ev.id])

        assert called == []
        assert len(result["failures"]) == 1
        assert "no_tsa_token" in result["failures"][0]["error"]
