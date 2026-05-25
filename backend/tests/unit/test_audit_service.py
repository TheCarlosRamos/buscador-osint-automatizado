"""Unit tests for the audit-trail service (issue #75).

The Postgres-only behaviours (FK enforcement, append-only trigger) are covered
by ``backend/tests/integration/test_audit_service_postgres.py``. These tests
exercise the service's pure-Python contract on an in-memory SQLite session.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

import src.audit as audit_pkg
from database.connection import Base
from database.models import AuditLog
from src.audit.service import (
    get_history_by_evidence,
    get_history_by_record,
    get_history_by_user,
    record_audit,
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


class TestRecordAudit:
    def test_writes_row_with_expected_columns(self, db: Session):
        row = record_audit(
            db,
            user_id=42,
            action="DOWNLOAD_DOSSIE",
            target_table="dossiers",
            target_id=7,
            ip="192.0.2.1",
            user_agent="pytest/1.0",
            evidence_id=None,
            details={"reason": "warrant_42"},
        )

        assert row.id is not None
        assert row.user_id == 42
        assert row.actor == "user:42"
        assert row.action == "DOWNLOAD_DOSSIE"
        assert row.entity_type == "dossiers"
        assert row.entity_id == "7"
        assert row.evidence_id is None
        assert row.payload["ip"] == "192.0.2.1"
        assert row.payload["user_agent"] == "pytest/1.0"
        assert row.payload["reason"] == "warrant_42"

    def test_anonymous_actor_when_user_id_none(self, db: Session):
        row = record_audit(
            db,
            user_id=None,
            action="LOGIN_FAILED",
            target_table="users",
            ip=None,
            user_agent=None,
            details={"email": "x@example.com"},
        )

        assert row.actor == "anonymous"
        assert row.user_id is None
        assert row.entity_id is None
        assert row.payload["ip"] is None
        assert row.payload["user_agent"] is None
        assert row.payload["email"] == "x@example.com"

    def test_evidence_id_stored_in_dedicated_column(self, db: Session):
        # Use case: "who downloaded this evidence". The FK column makes this
        # query trivial — the row also keeps generic entity_type/_id for the
        # parent record.
        row = record_audit(
            db,
            user_id=1,
            action="VIEW_EVIDENCE",
            target_table="evidences",
            target_id=99,
            evidence_id=99,
            ip="10.0.0.1",
            user_agent="curl",
        )

        assert row.evidence_id == 99
        assert row.user_id == 1
        assert row.entity_id == "99"

    def test_explicit_ip_overrides_details_ip(self, db: Session):
        # The explicit ip parameter is the network-of-record. A caller that
        # accidentally also stuffs `ip` into `details` must not corrupt the
        # forensic field.
        row = record_audit(
            db,
            user_id=1,
            action="X",
            target_table="users",
            ip="192.0.2.5",
            user_agent="real-ua",
            details={"ip": "1.2.3.4", "user_agent": "spoofed-ua"},
        )

        assert row.payload["ip"] == "192.0.2.5"
        assert row.payload["user_agent"] == "real-ua"

    def test_explicit_actor_overrides_user_id(self, db: Session):
        # System actions need a custom actor string ("system:etl",
        # "system:bootstrap"). When supplied, ``actor`` wins over any
        # ``user_id`` derivation (#126).
        row = record_audit(
            db,
            actor="system:etl",
            action="etl.load",
            target_table="searches",
            target_id=99,
            ip=None,
            user_agent=None,
            details={"evidence_ids": [1, 2, 3]},
        )

        assert row.actor == "system:etl"
        assert row.user_id is None
        assert row.payload["evidence_ids"] == [1, 2, 3]

    def test_explicit_actor_wins_over_user_id_when_both_supplied(self, db: Session):
        # Belt-and-suspenders: even if a caller passes both, the explicit
        # actor label is what gets stored.
        row = record_audit(
            db,
            actor="system:bootstrap",
            user_id=42,
            action="user_created",
            target_table="users",
            target_id=99,
            ip=None,
            user_agent=None,
        )

        assert row.actor == "system:bootstrap"
        assert row.user_id == 42

    def test_neither_actor_nor_user_id_defaults_to_anonymous(self, db: Session):
        # Re-pin the default-anonymous behaviour now that ``user_id`` is also
        # an optional parameter.
        row = record_audit(
            db,
            action="probe",
            target_table="users",
            ip=None,
            user_agent=None,
        )

        assert row.actor == "anonymous"

    def test_returned_row_is_flushed_with_id(self, db: Session):
        row = record_audit(
            db,
            user_id=1,
            action="X",
            target_table="users",
            ip="1.1.1.1",
            user_agent="ua",
        )

        assert row.id is not None
        assert db.query(AuditLog).filter_by(id=row.id).count() == 1


class TestQueryHelpers:
    def _seed(self, db: Session) -> None:
        record_audit(db, user_id=1, action="LOGIN", target_table="users", target_id=1, ip="1.1.1.1", user_agent="ua")
        record_audit(
            db,
            user_id=1,
            action="DOWNLOAD",
            target_table="dossiers",
            target_id=10,
            evidence_id=100,
            ip="1.1.1.1",
            user_agent="ua",
        )
        record_audit(db, user_id=2, action="LOGIN", target_table="users", target_id=2, ip="2.2.2.2", user_agent="ua")
        record_audit(
            db,
            user_id=2,
            action="VIEW_EVIDENCE",
            target_table="evidences",
            target_id=200,
            evidence_id=200,
            ip="2.2.2.2",
            user_agent="ua",
        )

    def test_get_history_by_user(self, db: Session):
        self._seed(db)
        rows = get_history_by_user(db, 1)
        assert {r.action for r in rows} == {"LOGIN", "DOWNLOAD"}
        assert all(r.actor == "user:1" for r in rows)

    def test_get_history_by_record(self, db: Session):
        self._seed(db)
        rows = get_history_by_record(db, "dossiers", 10)
        assert len(rows) == 1
        assert rows[0].action == "DOWNLOAD"
        assert rows[0].actor == "user:1"

    def test_get_history_by_evidence(self, db: Session):
        self._seed(db)
        rows = get_history_by_evidence(db, 100)
        assert len(rows) == 1
        assert rows[0].action == "DOWNLOAD"
        assert rows[0].evidence_id == 100

    def test_get_history_returns_empty_when_no_match(self, db: Session):
        assert get_history_by_user(db, 999) == []
        assert get_history_by_record(db, "users", 999) == []
        assert get_history_by_evidence(db, 999) == []

    def test_results_ordered_newest_first(self, db: Session):
        first = record_audit(db, user_id=5, action="A", target_table="users", target_id=5, ip="x", user_agent="x")
        second = record_audit(db, user_id=5, action="B", target_table="users", target_id=5, ip="x", user_agent="x")

        rows = get_history_by_user(db, 5)
        # SQLite stores both with the same created_at second; the secondary
        # sort by id desc keeps the order deterministic.
        assert [r.id for r in rows] == [second.id, first.id]


class TestNoMutationApi:
    def test_module_does_not_export_update_or_delete(self):
        """The service is strictly append-only — issue #75's restrição arquitetural."""
        for name in audit_pkg.__all__:
            assert not name.startswith("update_")
            assert not name.startswith("delete_")
        # And there are no such symbols hiding inside the public module either.
        for attr in dir(audit_pkg):
            assert not attr.startswith("update_audit")
            assert not attr.startswith("delete_audit")
