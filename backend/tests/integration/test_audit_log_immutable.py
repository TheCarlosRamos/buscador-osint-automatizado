"""Integration test: audit_logs is append-only at the database level.

Validates the trigger added by migration 0005_audit_log_immutable. This is the
last-line-of-defence chain-of-custody guarantee — even if the application
layer has a bug, audit history cannot be rewritten.

Requires a Postgres instance with all migrations applied. Skips when the env
vars aren't set so unit-only environments still pass.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import InternalError, ProgrammingError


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
def engine():
    url = _database_url()
    if not url:
        pytest.skip("Postgres env vars not set (POSTGRES_USER/PASSWORD/HOST/DB)")
    eng = create_engine(url)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"Postgres not reachable: {exc}")
    yield eng
    eng.dispose()


@pytest.fixture
def seeded_audit_row(engine):
    """Insert an audit row inside a savepoint and return its id; cleaned up via bypass."""
    with engine.begin() as conn:
        result = conn.execute(
            text(
                """
                INSERT INTO audit_logs (actor, action, payload)
                VALUES ('test:immutable', 'test.seed', '{}')
                RETURNING id
                """
            )
        )
        row_id = result.scalar_one()
    yield row_id
    # Cleanup using the documented bypass so the test leaves no residue.
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL audit_log.allow_writes = 'on'"))
        conn.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": row_id})


@pytest.mark.integration
class TestAuditLogImmutability:
    def test_update_is_rejected(self, engine, seeded_audit_row):
        with pytest.raises((InternalError, ProgrammingError)) as exc, engine.begin() as conn:
            conn.execute(
                text("UPDATE audit_logs SET actor = 'tampered' WHERE id = :id"),
                {"id": seeded_audit_row},
            )
        assert "append-only" in str(exc.value).lower() or "42501" in str(exc.value)

    def test_delete_is_rejected(self, engine, seeded_audit_row):
        with pytest.raises((InternalError, ProgrammingError)) as exc, engine.begin() as conn:
            conn.execute(
                text("DELETE FROM audit_logs WHERE id = :id"),
                {"id": seeded_audit_row},
            )
        assert "append-only" in str(exc.value).lower() or "42501" in str(exc.value)

    def test_bypass_marker_allows_writes_within_session(self, engine):
        """Migrations that need to rewrite the table set audit_log.allow_writes = on."""
        with engine.begin() as conn:
            row_id = conn.execute(
                text(
                    """
                    INSERT INTO audit_logs (actor, action, payload)
                    VALUES ('test:bypass', 'test.bypass', '{}')
                    RETURNING id
                    """
                )
            ).scalar_one()

        with engine.begin() as conn:
            conn.execute(text("SET LOCAL audit_log.allow_writes = 'on'"))
            conn.execute(
                text("UPDATE audit_logs SET actor = 'rewritten' WHERE id = :id"),
                {"id": row_id},
            )
            conn.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": row_id})

    def test_insert_still_works(self, engine):
        """The trigger only blocks UPDATE/DELETE, never INSERT."""
        with engine.begin() as conn:
            row_id = conn.execute(
                text(
                    """
                    INSERT INTO audit_logs (actor, action, payload)
                    VALUES ('test:insert', 'test.insert', '{}')
                    RETURNING id
                    """
                )
            ).scalar_one()
            assert row_id is not None
        # Cleanup via bypass.
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL audit_log.allow_writes = 'on'"))
            conn.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": row_id})
