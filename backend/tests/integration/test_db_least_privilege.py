"""Integration test: api_worker has only the privileges granted in #78.

Connects to Postgres twice — once as the migration superuser (to seed and
clean up), once as ``api_worker`` (to assert the privilege denials). The
test sets a known password on api_worker via ALTER ROLE so it works in dev
environments where init_roles.sh did not run on the existing data volume.
"""

from __future__ import annotations

import os
import secrets

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError


def _superuser_url() -> str | None:
    user = os.getenv("POSTGRES_USER")
    password = os.getenv("POSTGRES_PASSWORD")
    host = os.getenv("POSTGRES_HOST")
    db = os.getenv("POSTGRES_DB")
    port = os.getenv("POSTGRES_PORT", "5432")
    if not all([user, password, host, db]):
        return None
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}"


def _api_worker_url(password: str) -> str:
    host = os.getenv("POSTGRES_HOST", "localhost")
    db = os.getenv("POSTGRES_DB", "osint_dev")
    port = os.getenv("POSTGRES_PORT", "5432")
    return f"postgresql+psycopg://api_worker:{password}@{host}:{port}/{db}"


@pytest.fixture
def superuser_engine():
    url = _superuser_url()
    if not url:
        pytest.skip("Postgres superuser env vars not set")
    eng = create_engine(url)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"Postgres not reachable: {exc}")
    yield eng
    eng.dispose()


@pytest.fixture
def api_worker_engine(superuser_engine):
    """Set a known password on the api_worker role and return an engine for it."""
    pw = secrets.token_urlsafe(24)
    with superuser_engine.begin() as conn:
        conn.execute(text(f"ALTER ROLE api_worker WITH LOGIN PASSWORD '{pw}'"))  # noqa: S608
    eng = create_engine(_api_worker_url(pw))
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"api_worker login not working — did 0008 run? ({exc})")
    yield eng
    eng.dispose()


@pytest.fixture
def seeded_evidence(superuser_engine):
    """Insert a search + evidence row using the superuser, return the evidence id."""
    with superuser_engine.begin() as conn:
        search_id = conn.execute(
            text(
                """
                INSERT INTO searches (query, status)
                VALUES ('priv-test', 'running')
                RETURNING id
                """
            )
        ).scalar_one()
        evidence_id = conn.execute(
            text(
                """
                INSERT INTO evidences (search_id, source, source_url, storage_path, sha256, content_type)
                VALUES (:sid, 'test', 'https://example.com', '/tmp/x', 'a' || repeat('0', 63), 'text/plain')
                RETURNING id
                """
            ),
            {"sid": search_id},
        ).scalar_one()
    yield evidence_id, search_id
    with superuser_engine.begin() as conn:
        conn.execute(text("DELETE FROM evidences WHERE id = :i"), {"i": evidence_id})
        conn.execute(text("DELETE FROM searches WHERE id = :i"), {"i": search_id})


@pytest.fixture
def seeded_audit(superuser_engine):
    """Insert an audit row via the bypass marker, return its id; cleanup afterward."""
    with superuser_engine.begin() as conn:
        row_id = conn.execute(
            text(
                """
                INSERT INTO audit_logs (actor, action, payload)
                VALUES ('test:priv', 'test.priv', '{}')
                RETURNING id
                """
            )
        ).scalar_one()
    yield row_id
    with superuser_engine.begin() as conn:
        conn.execute(text("SET LOCAL audit_log.allow_writes = 'on'"))
        conn.execute(text("DELETE FROM audit_logs WHERE id = :i"), {"i": row_id})


@pytest.mark.integration
class TestApiWorkerLeastPrivilege:
    def test_api_worker_can_select_audit_logs(self, api_worker_engine, seeded_audit):
        with api_worker_engine.connect() as conn:
            count = conn.execute(
                text("SELECT count(*) FROM audit_logs WHERE id = :i"),
                {"i": seeded_audit},
            ).scalar_one()
        assert count == 1

    def test_api_worker_can_insert_into_audit_logs(self, api_worker_engine):
        with api_worker_engine.begin() as conn:
            new_id = conn.execute(
                text(
                    """
                    INSERT INTO audit_logs (actor, action, payload)
                    VALUES ('api_worker:test', 'test.api_worker.insert', '{}')
                    RETURNING id
                    """
                )
            ).scalar_one()
            assert new_id is not None

    def test_api_worker_cannot_delete_from_audit_logs(self, api_worker_engine, seeded_audit):
        with pytest.raises(ProgrammingError) as exc, api_worker_engine.begin() as conn:
            conn.execute(text("DELETE FROM audit_logs WHERE id = :i"), {"i": seeded_audit})
        assert "permission denied" in str(exc.value).lower() or "42501" in str(exc.value)

    def test_api_worker_cannot_update_evidences(self, api_worker_engine, seeded_evidence):
        evidence_id, _ = seeded_evidence
        with pytest.raises(ProgrammingError) as exc, api_worker_engine.begin() as conn:
            conn.execute(
                text("UPDATE evidences SET sha256 = repeat('b', 64) WHERE id = :i"),
                {"i": evidence_id},
            )
        assert "permission denied" in str(exc.value).lower() or "42501" in str(exc.value)

    def test_api_worker_can_insert_evidence(self, api_worker_engine, seeded_evidence):
        _, search_id = seeded_evidence
        with api_worker_engine.begin() as conn:
            new_id = conn.execute(
                text(
                    """
                    INSERT INTO evidences (search_id, source, source_url, storage_path, sha256, content_type)
                    VALUES (:sid, 'api', 'https://example.com', '/tmp/y', 'b' || repeat('0', 63), 'text/plain')
                    RETURNING id
                    """
                ),
                {"sid": search_id},
            ).scalar_one()
            assert new_id is not None
            # Cleanup using a separate superuser connection — api_worker can't delete evidences either.
        # Cleanup is handled by the seeded_evidence fixture teardown via cascade-friendly DELETE
        # of evidences for that search; do an explicit superuser cleanup here instead.
        from sqlalchemy import create_engine as _ce

        cleanup_url = _superuser_url()
        if cleanup_url:
            su_engine = _ce(cleanup_url)
            with su_engine.begin() as conn:
                conn.execute(text("DELETE FROM evidences WHERE id = :i"), {"i": new_id})
            su_engine.dispose()

    def test_api_worker_cannot_delete_users(self, api_worker_engine, superuser_engine):
        """Hard-deleting a user would orphan inquiries / searches / audit rows
        that reference them by FK and break the chain-of-custody trail.
        Account deactivation is a soft-delete (status = 'inactive')."""
        with superuser_engine.begin() as conn:
            user_id = conn.execute(
                text(
                    """
                    INSERT INTO users (name, email, password_hash, status, role)
                    VALUES ('priv-test', 'priv-test-' || extract(epoch from now())::text || '@example.com',
                            'x', 'active', 'INVESTIGATOR')
                    RETURNING id
                    """
                )
            ).scalar_one()
        try:
            with pytest.raises(ProgrammingError) as exc, api_worker_engine.begin() as conn:
                conn.execute(text("DELETE FROM users WHERE id = :i"), {"i": user_id})
            assert "permission denied" in str(exc.value).lower() or "42501" in str(exc.value)

            # Soft-delete (UPDATE) must still work — that's how the API deactivates accounts.
            with api_worker_engine.begin() as conn:
                conn.execute(
                    text("UPDATE users SET status = 'inactive' WHERE id = :i"),
                    {"i": user_id},
                )
        finally:
            with superuser_engine.begin() as conn:
                conn.execute(text("DELETE FROM users WHERE id = :i"), {"i": user_id})
