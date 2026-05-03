"""Unit tests for the strict ``UserStatus`` enum (issue #125).

Mirror of ``test_role_enum.py`` — pins the same service-layer / DB-layer
guarantee for ``users.status`` that #122 established for ``users.role``: a
non-HTTP caller (CLI, Celery, REPL) cannot insert a typo'd status and lock
a user out of every login attempt.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import Role, User, UserStatus
from src.auth import security
from src.auth.service import (
    InvalidStatusError,
    create_user,
    update_user_status,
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


def _make_user(db: Session, *, status: UserStatus | str = UserStatus.ACTIVE) -> User:
    """Build a user row directly via the ORM so the test can target the status
    coercion path independently of the public ``create_user`` service."""
    user = User(
        name="X",
        email="x@example.com",
        password_hash=security.hash_password("hunter2-strong"),
        role=Role.INVESTIGATOR,
        status=status,
    )
    db.add(user)
    db.flush()
    return user


class TestUserStatusEnumValues:
    def test_all_three_values_exist(self):
        assert {s.value for s in UserStatus} == {"active", "inactive", "suspended"}

    def test_status_subclasses_str(self):
        # Subclassing ``str`` keeps ``user.status == "active"`` working for
        # call sites that have not migrated to enum members yet.
        assert isinstance(UserStatus.ACTIVE, str)
        assert UserStatus.ACTIVE == "active"

    def test_values_are_lower_case(self):
        # Lower-case matches the existing data on disk and the historical
        # Pydantic ``Literal["active", "inactive", "suspended"]`` alias.
        for member in UserStatus:
            assert member.value == member.value.lower()


class TestCreateUserStatusValidation:
    def test_invalid_status_raises_invalid_status_error(self, db: Session):
        with pytest.raises(InvalidStatusError, match="actve"):
            create_user(
                db,
                name="Alice",
                email="alice@example.com",
                plain_password="hunter2-strong",
                role=Role.INVESTIGATOR,
                status="actve",  # typo
                actor="test",
            )

    def test_invalid_status_subclasses_value_error(self, db: Session):
        # Existing callers that catch ``ValueError`` keep working.
        with pytest.raises(ValueError, match="invalid_status"):
            create_user(
                db,
                name="Alice",
                email="alice@example.com",
                plain_password="hunter2-strong",
                role=Role.INVESTIGATOR,
                status="not-a-status",
                actor="test",
            )

    def test_create_user_with_enum_member_succeeds(self, db: Session):
        user = create_user(
            db,
            name="Bob",
            email="bob@example.com",
            plain_password="hunter2-strong",
            role=Role.INVESTIGATOR,
            status=UserStatus.SUSPENDED,
            actor="test",
        )
        assert user.status == UserStatus.SUSPENDED

    def test_create_user_with_string_status_still_succeeds(self, db: Session):
        # Backwards compat: existing callers passing strings continue to work.
        user = create_user(
            db,
            name="Carol",
            email="carol@example.com",
            plain_password="hunter2-strong",
            role=Role.INVESTIGATOR,
            status="inactive",
            actor="test",
        )
        assert user.status == UserStatus.INACTIVE

    def test_create_user_default_is_active(self, db: Session):
        user = create_user(
            db,
            name="Dave",
            email="dave@example.com",
            plain_password="hunter2-strong",
            role=Role.INVESTIGATOR,
            actor="test",
        )
        assert user.status == UserStatus.ACTIVE


class TestUpdateUserStatusValidation:
    def test_invalid_status_raises_invalid_status_error(self, db: Session):
        user = _make_user(db)
        with pytest.raises(InvalidStatusError, match="actve"):
            update_user_status(db, user.id, "actve", actor="test")

    def test_invalid_status_subclasses_value_error(self, db: Session):
        user = _make_user(db)
        with pytest.raises(ValueError, match="invalid_status"):
            update_user_status(db, user.id, "actve", actor="test")

    def test_with_enum_member_succeeds(self, db: Session):
        user = _make_user(db, status=UserStatus.ACTIVE)
        result = update_user_status(db, user.id, UserStatus.INACTIVE, actor="test")
        assert result.status == UserStatus.INACTIVE

    def test_with_string_still_succeeds(self, db: Session):
        # Backwards compat for callers passing raw strings.
        user = _make_user(db, status=UserStatus.ACTIVE)
        result = update_user_status(db, user.id, "suspended", actor="test")
        assert result.status == UserStatus.SUSPENDED


class TestSqlAlchemyEnforcesEnumOnInsert:
    def test_typo_status_via_orm_insert_raises(self, db: Session):
        # The ``Enum(..., validate_strings=True)`` column rejects unknown
        # values at flush time even when the caller went around the service.
        rogue = User(
            name="Rogue",
            email="rogue@example.com",
            password_hash="x",
            role=Role.INVESTIGATOR,
            status="actve",  # typo
        )
        db.add(rogue)
        with pytest.raises((LookupError, StatementError)):
            db.flush()
