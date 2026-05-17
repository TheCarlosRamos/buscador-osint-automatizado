"""Integration test for the standalone admin seeder against real Postgres (#76).

Companion to ``tests/unit/test_seed.py``: the unit test uses in-memory SQLite
for fast feedback, this one runs the same ``seed_admin_user`` against the live
Postgres so the schema (UNIQUE on email, NOT NULL constraints, default
timestamps) is exercised exactly the way it is in production.

Skips when the Postgres env vars aren't set so the test stays optional in
unit-only environments.
"""

from __future__ import annotations

import os
import secrets

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from database.models import User
from database.seed import seed_admin_user


def _superuser_url() -> str | None:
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
    url = _superuser_url()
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
def unique_admin_email():
    """Per-run unique email so parallel CI runs don't collide on the unique key."""
    return f"seed-int-test-{secrets.token_hex(6)}@example.com"


@pytest.mark.integration
class TestSeedAdminUserAgainstPostgres:
    def test_creates_then_idempotent_against_real_postgres(self, session, monkeypatch, unique_admin_email):
        monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", unique_admin_email)
        monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "s3cure-pw")
        monkeypatch.setenv("BOOTSTRAP_ADMIN_NAME", "Postgres Seed Test")

        try:
            user, created, updated = seed_admin_user(session)
            assert created is True
            assert updated is False
            assert user.role == "ADMINISTRATOR"
            assert user.status == "active"
            assert user.password_hash.startswith("$2")  # bcrypt prefix
            assert user.created_at is not None  # server default fired

            # Second invocation: idempotent no-op.
            user_again, created_again, updated_again = seed_admin_user(session)
            assert created_again is False
            assert updated_again is False
            assert user_again.id == user.id
            assert session.query(User).filter(User.email == unique_admin_email).count() == 1
        finally:
            session.execute(text("DELETE FROM users WHERE email = :e"), {"e": unique_admin_email})
            session.commit()
