"""Integration test: api_worker can INSERT into post-0008 tables (issue #258).

Before migration 0029 landed, ``api_worker`` lacked GRANTs on tables created
between revisions 0009 and 0028. INSERT into ``notifications`` failed with
``permission denied for sequence notifications_id_seq``. This test asserts
the grants are now in place by performing one INSERT per affected table as
the ``api_worker`` role.

Re-uses the ``superuser_engine`` / ``api_worker_engine`` fixtures from
``test_db_least_privilege.py``-style scaffolding: connect once as the
migration role to seed FK parents, then once as ``api_worker`` to perform
the writes that would have failed pre-0029.
"""

from __future__ import annotations

import os
import secrets

import pytest
from sqlalchemy import create_engine, text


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
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Postgres not reachable: {exc}")
    yield eng
    eng.dispose()


@pytest.fixture
def api_worker_engine(superuser_engine):
    """Reset the api_worker password to a known value and return an engine."""
    pw = secrets.token_urlsafe(24)
    with superuser_engine.begin() as conn:
        conn.execute(text(f"ALTER ROLE api_worker WITH LOGIN PASSWORD '{pw}'"))  # noqa: S608
    eng = create_engine(_api_worker_url(pw))
    yield eng
    eng.dispose()


@pytest.fixture
def seeded_user_id(superuser_engine):
    """Insert a User row and return its id — required as FK target for notifications."""
    with superuser_engine.begin() as conn:
        row = conn.execute(
            text(
                """
                INSERT INTO users (name, email, password_hash, status, role)
                VALUES (:name, :email, 'x', 'active', 'INVESTIGATOR')
                ON CONFLICT (email) DO UPDATE SET name = EXCLUDED.name
                RETURNING id
                """
            ),
            {
                "name": "test_grants_user",
                "email": f"test_grants_{secrets.token_hex(4)}@example.test",
            },
        ).first()
    return row[0]


@pytest.fixture
def seeded_search_id(superuser_engine):
    """Insert a Search row and return its id — FK target for collection_results, dossiers."""
    with superuser_engine.begin() as conn:
        row = conn.execute(
            text(
                """
                INSERT INTO searches (query, status)
                VALUES ('test_grants_search', 'running')
                RETURNING id
                """
            )
        ).first()
    return row[0]


@pytest.mark.integration
class TestApiWorkerCanInsertPost0008Tables:
    """Each test exercises one previously-broken INSERT path."""

    def test_can_insert_into_notifications(self, api_worker_engine, seeded_user_id):
        """The originally-observed failure: permission denied on notifications_id_seq."""
        with api_worker_engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO notifications
                        (recipient_user_id, notification_type, subject, body, status)
                    VALUES (:uid, 'email', 'subject', 'body', 'pending')
                    """
                ),
                {"uid": seeded_user_id},
            )

    def test_can_insert_into_search_criteria(self, api_worker_engine, seeded_search_id):
        with api_worker_engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO search_criteria (search_id, criterion_type, criterion_value)
                    VALUES (:sid, 'cpf', '12345678901')
                    """
                ),
                {"sid": seeded_search_id},
            )

    def test_can_insert_into_collection_results(self, api_worker_engine, seeded_search_id):
        with api_worker_engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO collection_results
                        (search_id, status, content_hash, collected_at)
                    VALUES (:sid, 'success', :hash, NOW())
                    """
                ),
                {"sid": seeded_search_id, "hash": "a" * 64},
            )

    def test_can_insert_into_dossiers(self, api_worker_engine, seeded_search_id, seeded_user_id):
        with api_worker_engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO dossiers
                        (search_id, generated_by, status, classification, storage_path, sha256)
                    VALUES (:sid, :uid, 'pending', 'PUBLICO', '/x', :hash)
                    """
                ),
                {"sid": seeded_search_id, "uid": seeded_user_id, "hash": "b" * 64},
            )

    def test_can_insert_into_scraper_health_history(self, api_worker_engine):
        """Sample insert against scraper_health_history — has its own FK to sources."""
        with api_worker_engine.begin() as conn:
            row = conn.execute(text("SELECT id FROM sources LIMIT 1")).first()
            if row is None:
                pytest.skip("no sources rows exist; can't exercise FK path")
            conn.execute(
                text(
                    """
                    INSERT INTO scraper_health_history (source_id, success_count, failure_count)
                    VALUES (:sid, 0, 0)
                    """
                ),
                {"sid": row[0]},
            )
