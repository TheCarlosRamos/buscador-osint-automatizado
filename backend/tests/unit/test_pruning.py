"""Unit tests for the data-pruning routines (issue #79).

Uses an in-memory SQLite session that mirrors the live Postgres schema for
the three lifecycle tables, plus a fake S3 client. Postgres-specific
features (partitioning, triggers) are not exercised here — the integration
test in test_pruning_safety.py covers the end-to-end invariants.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from database.connection import Base
from database.models import (
    DataExport,
    Person,
    Search,
    TemporaryCollectionResult,
    User,
    UserSession,
)
from src.lifecycle.pruning import (
    PROTECTED_TABLES,
    PruningSafetyError,
    prune_expired_exports,
    prune_expired_temporary_results,
    prune_revoked_sessions,
)


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            UserSession.__table__,
            Search.__table__,
            Person.__table__,
            TemporaryCollectionResult.__table__,
            DataExport.__table__,
        ],
    )
    with Session(engine) as s:
        yield s
    engine.dispose()


@pytest.fixture
def now():
    return datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def admin_user(session):
    user = User(
        email="admin@example.com",
        name="Admin",
        password_hash="x",
        role="ADMINISTRATOR",
        status="active",
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@pytest.mark.unit
class TestProtectedTables:
    def test_protected_tables_includes_chain_of_custody(self):
        assert "evidences" in PROTECTED_TABLES
        assert "audit_logs" in PROTECTED_TABLES
        assert "dossiers" in PROTECTED_TABLES


@pytest.mark.unit
class TestPruneExpiredTemporaryResults:
    def test_deletes_only_expired_rows(self, session, now):
        search = Search(query="x", status="running")
        session.add(search)
        session.commit()

        session.add_all(
            [
                TemporaryCollectionResult(search_id=search.id, expires_at=now - timedelta(days=1)),
                TemporaryCollectionResult(search_id=search.id, expires_at=now - timedelta(hours=1)),
                TemporaryCollectionResult(search_id=search.id, expires_at=now + timedelta(days=1)),
            ]
        )
        session.commit()

        deleted = prune_expired_temporary_results(session, now=now)
        assert deleted == 2
        remaining = session.query(TemporaryCollectionResult).all()
        assert len(remaining) == 1
        # SQLite strips tzinfo on roundtrip, so compare against the naive form.
        assert remaining[0].expires_at.replace(tzinfo=UTC) > now

    def test_returns_zero_when_nothing_expired(self, session, now):
        deleted = prune_expired_temporary_results(session, now=now)
        assert deleted == 0


@pytest.mark.unit
class TestPruneRevokedSessions:
    def test_deletes_revoked_older_than_retention(self, session, admin_user, now):
        old_revoked = UserSession(
            user_id=admin_user.id,
            refresh_token_hash="a" * 64,
            expires_at=now + timedelta(days=30),
            revoked_at=now - timedelta(days=45),
        )
        recent_revoked = UserSession(
            user_id=admin_user.id,
            refresh_token_hash="b" * 64,
            expires_at=now + timedelta(days=30),
            revoked_at=now - timedelta(days=10),
        )
        active = UserSession(
            user_id=admin_user.id,
            refresh_token_hash="c" * 64,
            expires_at=now + timedelta(days=30),
            revoked_at=None,
        )
        session.add_all([old_revoked, recent_revoked, active])
        session.commit()

        deleted = prune_revoked_sessions(session, retention_days=30, now=now)
        assert deleted == 1
        remaining_hashes = {s.refresh_token_hash for s in session.query(UserSession).all()}
        assert remaining_hashes == {"b" * 64, "c" * 64}

    def test_deletes_expired_sessions_too(self, session, admin_user, now):
        expired = UserSession(
            user_id=admin_user.id,
            refresh_token_hash="d" * 64,
            expires_at=now - timedelta(days=60),  # expired well past retention
            revoked_at=None,
        )
        session.add(expired)
        session.commit()

        deleted = prune_revoked_sessions(session, retention_days=30, now=now)
        assert deleted == 1


@pytest.mark.unit
class TestPruneExpiredExports:
    def test_deletes_rows_and_storage_objects(self, session, admin_user, now):
        old_export = DataExport(
            requested_by=admin_user.id,
            storage_path="exports/2025-01/old.zip",
            generated_at=now - timedelta(days=45),
        )
        recent_export = DataExport(
            requested_by=admin_user.id,
            storage_path="exports/2026-05/recent.zip",
            generated_at=now - timedelta(days=10),
        )
        session.add_all([old_export, recent_export])
        session.commit()

        s3 = MagicMock()
        result = prune_expired_exports(session, s3_client=s3, bucket="osint-exports", retention_days=30, now=now)

        assert result == {"rows_deleted": 1, "objects_deleted": 1}
        s3.delete_object.assert_called_once_with(Bucket="osint-exports", Key="exports/2025-01/old.zip")
        remaining_paths = {e.storage_path for e in session.query(DataExport).all()}
        assert remaining_paths == {"exports/2026-05/recent.zip"}

    def test_storage_failure_keeps_row_for_retry(self, session, admin_user, now):
        old_export = DataExport(
            requested_by=admin_user.id,
            storage_path="exports/will-fail.zip",
            generated_at=now - timedelta(days=45),
        )
        session.add(old_export)
        session.commit()

        s3 = MagicMock()
        s3.delete_object.side_effect = RuntimeError("seaweedfs unreachable")

        result = prune_expired_exports(session, s3_client=s3, bucket="osint-exports", retention_days=30, now=now)

        assert result == {"rows_deleted": 0, "objects_deleted": 0}
        # Row must still be present so a later run can retry.
        assert session.query(DataExport).count() == 1

    def test_export_with_no_storage_path_still_deletes_row(self, session, admin_user, now):
        old_export = DataExport(
            requested_by=admin_user.id,
            storage_path=None,
            generated_at=now - timedelta(days=45),
        )
        session.add(old_export)
        session.commit()

        s3 = MagicMock()
        result = prune_expired_exports(session, s3_client=s3, bucket="osint-exports", retention_days=30, now=now)

        assert result == {"rows_deleted": 1, "objects_deleted": 0}
        s3.delete_object.assert_not_called()


@pytest.mark.unit
class TestEnvVarRetentionParsing:
    def test_invalid_int_raises(self, session, admin_user, monkeypatch):
        monkeypatch.setenv("SESSION_RETENTION_DAYS", "not-a-number")
        with pytest.raises(PruningSafetyError, match="SESSION_RETENTION_DAYS"):
            prune_revoked_sessions(session)

    def test_zero_or_negative_raises(self, session, admin_user, monkeypatch):
        monkeypatch.setenv("SESSION_RETENTION_DAYS", "0")
        with pytest.raises(PruningSafetyError, match="SESSION_RETENTION_DAYS"):
            prune_revoked_sessions(session)

    def test_unset_uses_default_30_days(self, session, admin_user, now, monkeypatch):
        monkeypatch.delenv("SESSION_RETENTION_DAYS", raising=False)
        old = UserSession(
            user_id=admin_user.id,
            refresh_token_hash="e" * 64,
            expires_at=now - timedelta(days=60),
            revoked_at=None,
        )
        session.add(old)
        session.commit()

        deleted = prune_revoked_sessions(session, now=now)
        assert deleted == 1
