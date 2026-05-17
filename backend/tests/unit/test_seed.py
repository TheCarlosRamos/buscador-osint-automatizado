"""Unit tests for the bootstrap admin seeder (issue #76).

Validates the three behaviours called out in the acceptance criteria:

1. Idempotent: re-running with the same email is a no-op.
2. Fail-fast: missing BOOTSTRAP_ADMIN_EMAIL or BOOTSTRAP_ADMIN_PASSWORD
   raises ``SeedConfigError``.
3. The created user lands with role=ADMINISTRATOR and status=active, with
   a hashed (never plaintext) password.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from database.connection import Base
from database.models import User
from database.seed import SeedConfigError, seed_admin_user
from src.auth.security import verify_password


@pytest.fixture
def session():
    """In-memory SQLite session with just the User table.

    SQLite is intentional for the unit suite: the seeder only does
    ``session.query(User).filter(...).one_or_none()`` plus a single
    ``session.add()`` / ``commit()``, none of which depend on
    Postgres-specific features. Keeping this fast and dependency-free is the
    point — the end-to-end behaviour against the real Postgres engine is
    covered by ``tests/integration/test_seed_postgres.py``.
    """
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[User.__table__])
    with Session(engine) as s:
        yield s
    engine.dispose()


@pytest.mark.unit
class TestSeedAdminUser:
    def test_creates_admin_when_absent(self, monkeypatch, session):
        monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@example.com")
        monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "s3cure-pw")
        monkeypatch.setenv("BOOTSTRAP_ADMIN_NAME", "Test Admin")

        user, created, updated = seed_admin_user(session)

        assert created is True
        assert updated is False
        assert user.email == "admin@example.com"
        assert user.role == "ADMINISTRATOR"
        assert user.status == "active"
        assert user.name == "Test Admin"
        assert user.password_hash != "s3cure-pw"
        assert user.password_hash.startswith("$2")  # bcrypt prefix

    def test_idempotent_when_admin_already_present(self, monkeypatch, session):
        monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@example.com")
        monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "s3cure-pw")

        first, first_created, first_updated = seed_admin_user(session)
        second, second_created, second_updated = seed_admin_user(session)

        assert first_created is True
        assert first_updated is False
        assert second_created is False
        assert second_updated is False
        assert first.id == second.id
        assert session.query(User).filter(User.email == "admin@example.com").count() == 1

    def test_reset_password_updates_existing_admin_when_requested(self, monkeypatch, session):
        monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@example.com")
        monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "old-password")

        first, first_created, first_updated = seed_admin_user(session)

        monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "new-password")
        monkeypatch.setenv("BOOTSTRAP_ADMIN_NAME", "Updated Admin")
        monkeypatch.setenv("BOOTSTRAP_ADMIN_RESET_PASSWORD", "true")

        second, second_created, second_updated = seed_admin_user(session)

        assert first_created is True
        assert first_updated is False
        assert second_created is False
        assert second_updated is True
        assert first.id == second.id
        assert second.name == "Updated Admin"
        assert second.role == "ADMINISTRATOR"
        assert second.status == "active"
        assert verify_password("new-password", second.password_hash) is True

    def test_missing_email_raises_config_error(self, monkeypatch, session):
        monkeypatch.delenv("BOOTSTRAP_ADMIN_EMAIL", raising=False)
        monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "s3cure-pw")

        with pytest.raises(SeedConfigError, match="BOOTSTRAP_ADMIN_EMAIL"):
            seed_admin_user(session)

    def test_missing_password_raises_config_error(self, monkeypatch, session):
        monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin@example.com")
        monkeypatch.delenv("BOOTSTRAP_ADMIN_PASSWORD", raising=False)

        with pytest.raises(SeedConfigError, match="BOOTSTRAP_ADMIN_PASSWORD"):
            seed_admin_user(session)

    def test_missing_both_lists_both_in_error(self, monkeypatch, session):
        monkeypatch.delenv("BOOTSTRAP_ADMIN_EMAIL", raising=False)
        monkeypatch.delenv("BOOTSTRAP_ADMIN_PASSWORD", raising=False)

        with pytest.raises(SeedConfigError) as exc:
            seed_admin_user(session)
        assert "BOOTSTRAP_ADMIN_EMAIL" in str(exc.value)
        assert "BOOTSTRAP_ADMIN_PASSWORD" in str(exc.value)
