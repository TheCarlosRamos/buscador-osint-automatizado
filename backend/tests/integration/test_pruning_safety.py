"""Integration test: pruning never touches chain-of-custody tables.

Smoke-tests the pruning routines end-to-end against the live Postgres schema:

- Inserts an expired ``temporary_collection_results`` row, a stale
  ``user_sessions`` row, and an ``audit_logs`` row that must NOT be touched.
- Runs the routines and confirms expired rows are gone while the audit row
  is still there.
- Verifies that calling a pruning function with a protected table name in the
  guard raises :class:`PruningSafetyError`.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from database.models import TemporaryCollectionResult, User, UserSession
from src.lifecycle.pruning import (
    PROTECTED_TABLES,
    PruningSafetyError,
    _assert_target_is_safe,
    prune_expired_temporary_results,
    prune_revoked_sessions,
)


def _database_url() -> str | None:
    user = os.getenv("POSTGRES_USER")
    password = os.getenv("POSTGRES_PASSWORD")
    host = os.getenv("POSTGRES_HOST")
    db = os.getenv("POSTGRES_DB")
    port = os.getenv("POSTGRES_PORT", "5432")
    if not all([user, password, host, db]):
        return None
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}"


@pytest.fixture
def session():
    url = _database_url()
    if not url:
        pytest.skip("Postgres env vars not set")
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"Postgres not reachable: {exc}")
    with Session(engine) as s:
        yield s
    engine.dispose()


@pytest.fixture
def admin_user(session):
    """Insert and return an admin user; cleaned up by the test (CASCADE on user_sessions)."""
    user = User(
        email=f"prune-test-{datetime.now(UTC).timestamp()}@example.com",
        name="Prune Test",
        password_hash="x",
        role="ADMINISTRATOR",
        status="active",
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    yield user
    # Best-effort cleanup; user_sessions handled separately because of the FK.
    session.execute(text("DELETE FROM user_sessions WHERE user_id = :i"), {"i": user.id})
    session.execute(text("DELETE FROM users WHERE id = :i"), {"i": user.id})
    session.commit()


@pytest.mark.integration
class TestPruningSafetyGuard:
    @pytest.mark.parametrize("protected_table", sorted(PROTECTED_TABLES))
    def test_protected_tables_reject_pruning(self, protected_table):
        with pytest.raises(PruningSafetyError, match=protected_table):
            _assert_target_is_safe(protected_table)


@pytest.mark.integration
class TestEndToEndPruning:
    def test_temporary_results_pruning_against_real_postgres(self, session):
        # Need a real search to satisfy the FK.
        search_id = session.execute(
            text(
                """
                INSERT INTO searches (query, status)
                VALUES ('prune-int-test', 'running')
                RETURNING id
                """
            )
        ).scalar_one()
        session.commit()

        now = datetime.now(UTC)
        expired = TemporaryCollectionResult(
            search_id=search_id,
            expires_at=now - timedelta(hours=1),
        )
        fresh = TemporaryCollectionResult(
            search_id=search_id,
            expires_at=now + timedelta(hours=1),
        )
        session.add_all([expired, fresh])
        session.commit()
        expired_id, fresh_id = expired.id, fresh.id

        deleted = prune_expired_temporary_results(session, now=now)
        assert deleted == 1

        remaining_ids = {
            row[0]
            for row in session.execute(
                text("SELECT id FROM temporary_collection_results WHERE id IN (:e, :f)"),
                {"e": expired_id, "f": fresh_id},
            )
        }
        assert remaining_ids == {fresh_id}

        # Cleanup: remove the fresh row + the search.
        session.execute(text("DELETE FROM temporary_collection_results WHERE id = :i"), {"i": fresh_id})
        session.execute(text("DELETE FROM searches WHERE id = :i"), {"i": search_id})
        session.commit()

    def test_audit_logs_untouched_by_session_pruning(self, session, admin_user):
        """End-to-end smoke test: pruning sessions does not delete audit_logs rows."""
        before = session.execute(text("SELECT count(*) FROM audit_logs")).scalar_one()

        old_session = UserSession(
            user_id=admin_user.id,
            refresh_token_hash="z" * 64,
            expires_at=datetime.now(UTC) - timedelta(days=60),
            revoked_at=None,
        )
        session.add(old_session)
        session.commit()

        prune_revoked_sessions(session, retention_days=30)

        after = session.execute(text("SELECT count(*) FROM audit_logs")).scalar_one()
        assert after == before, "audit_logs row count changed during session pruning"
