"""Integration test: UserStatus round-trips with lowercase values (issue #257).

Before the SAEnum fix, reading a User row whose ``status`` column held the
canonical lowercase value (e.g. ``'active'``) raised ``LookupError: 'active'
is not among the defined enum values. Possible values: ACTIVE, INACTIVE,
SUSPENDED`` because SAEnum was comparing against enum NAMES rather than
VALUES.

The fix in ``backend/database/models.py`` adds ``values_callable`` so SAEnum
uses values for both write and read. This test asserts the round-trip:
insert a User via the ORM, expire the session, reload, and confirm the
status round-trips correctly.
"""

from __future__ import annotations

import os
import secrets

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from database.models import User, UserStatus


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
        pytest.skip("Postgres superuser env vars not set")
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Postgres not reachable: {exc}")
    session = Session(bind=engine)
    yield session
    session.rollback()
    session.close()
    engine.dispose()


@pytest.mark.integration
class TestUserStatusEnumRoundTrip:
    """Cover the previously-broken read path with each enum value."""

    def test_active_status_round_trips(self, session: Session):
        email = f"enum_test_{secrets.token_hex(4)}@example.test"
        user = User(name="enum_test", email=email, password_hash="x", role="INVESTIGATOR")
        # Default value is UserStatus.ACTIVE.value == "active"
        session.add(user)
        session.commit()
        user_id = user.id
        session.expire_all()

        reloaded = session.get(User, user_id)
        assert reloaded is not None
        assert reloaded.status == UserStatus.ACTIVE
        assert reloaded.status.value == "active"

    def test_inactive_status_round_trips(self, session: Session):
        email = f"enum_test_{secrets.token_hex(4)}@example.test"
        user = User(
            name="enum_test_inactive",
            email=email,
            password_hash="x",
            role="INVESTIGATOR",
            status=UserStatus.INACTIVE,
        )
        session.add(user)
        session.commit()
        user_id = user.id
        session.expire_all()

        reloaded = session.get(User, user_id)
        assert reloaded is not None
        assert reloaded.status == UserStatus.INACTIVE
        assert reloaded.status.value == "inactive"

    def test_lowercase_string_value_loads_via_query(self, session: Session):
        """Force the DB column to lowercase and verify the SAEnum read path accepts it.

        This is the exact regression the seed migration triggered: a row
        with ``status='active'`` (lowercase value, not name) loaded through
        SAEnum's read path. Pre-fix, this raised ``LookupError``.
        """
        email = f"enum_test_lower_{secrets.token_hex(4)}@example.test"
        session.execute(
            text(
                """
                INSERT INTO users (name, email, password_hash, status, role)
                VALUES (:n, :e, 'x', 'active', 'INVESTIGATOR')
                """
            ),
            {"n": "enum_test_lower", "e": email},
        )
        session.commit()
        session.expire_all()

        reloaded = session.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email}).scalar_one()
        user = session.get(User, reloaded)
        assert user is not None
        # The previously-broken read path: this attribute access raised
        # LookupError pre-#257.
        assert user.status == UserStatus.ACTIVE
