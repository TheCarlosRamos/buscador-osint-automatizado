"""Unit tests for the strict ``Role`` enum (issue #101).

The Pydantic boundary already validated the role string for HTTP requests;
these tests pin the equivalent guarantee at the **service / DB** layers so a
non-HTTP caller (CLI, Celery, REPL) cannot insert a typo'd role and lock the
user out of every protected route.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import Role, User
from src.auth import security
from src.auth.dependencies import require_role, role_iter
from src.auth.service import InvalidRoleError, create_user, has_role
from src.core.config import AuthSettings, SIEMSettings  # noqa: F401 - imported for completeness
from src.observability.wazuh import WazuhEmitter  # noqa: F401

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


class TestRoleEnumValues:
    def test_all_three_values_exist(self):
        assert {r.value for r in Role} == {"INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR"}

    def test_role_subclasses_str(self):
        # Subclassing ``str`` is what keeps ``user.role == "ADMINISTRATOR"``
        # comparisons working for callers that haven't migrated to the enum.
        assert isinstance(Role.ADMINISTRATOR, str)
        assert Role.ADMINISTRATOR == "ADMINISTRATOR"

    def test_role_iter_returns_enum_tuple(self):
        roles = tuple(role_iter())
        assert roles == (Role.INVESTIGATOR, Role.SUPERVISOR, Role.ADMINISTRATOR)


class TestCreateUserRoleValidation:
    def test_invalid_role_raises_invalid_role_error(self, db: Session):
        # Headline acceptance criterion of the issue: a typo'd role no longer
        # silently inserts garbage.
        with pytest.raises(InvalidRoleError, match="ADMIM"):
            create_user(
                db,
                name="Alice",
                email="alice@example.com",
                plain_password="hunter2-strong",
                role="ADMIM",
                actor="test",
            )

    def test_invalid_role_subclasses_value_error(self, db: Session):
        # Existing call sites that catch ``ValueError`` keep working unchanged.
        with pytest.raises(ValueError, match="invalid_role"):
            create_user(
                db,
                name="Alice",
                email="alice@example.com",
                plain_password="hunter2-strong",
                role="not-a-role",
                actor="test",
            )

    def test_create_user_with_enum_member_succeeds(self, db: Session):
        user = create_user(
            db,
            name="Bob",
            email="bob@example.com",
            plain_password="hunter2-strong",
            role=Role.ADMINISTRATOR,
            actor="test",
        )
        assert user.role == Role.ADMINISTRATOR

    def test_create_user_with_string_role_still_succeeds(self, db: Session):
        # Backwards compat: existing callers passing strings continue to work.
        user = create_user(
            db,
            name="Carol",
            email="carol@example.com",
            plain_password="hunter2-strong",
            role="SUPERVISOR",
            actor="test",
        )
        assert user.role == Role.SUPERVISOR


class TestHasRoleAcceptsBothForms:
    def _user(self, role_value: str) -> User:
        return User(
            name="X",
            email="x@example.com",
            password_hash=security.hash_password("hunter2-strong"),
            role=role_value,
            status="active",
        )

    def test_has_role_with_enum_members(self):
        user = self._user("SUPERVISOR")
        assert has_role(user, [Role.SUPERVISOR, Role.ADMINISTRATOR]) is True
        assert has_role(user, [Role.INVESTIGATOR]) is False

    def test_has_role_with_raw_strings(self):
        user = self._user("INVESTIGATOR")
        assert has_role(user, ["INVESTIGATOR"]) is True
        assert has_role(user, ["ADMINISTRATOR"]) is False

    def test_has_role_mixed_iterable(self):
        user = self._user("ADMINISTRATOR")
        assert has_role(user, ["INVESTIGATOR", Role.ADMINISTRATOR]) is True

    def test_has_role_drops_unknown_entries_silently(self):
        # A typo in the allow-list must NOT grant access — typo'd entry is
        # dropped, not matched.
        user = self._user("INVESTIGATOR")
        assert has_role(user, ["INVESTIGATOR-TYPO", "OTHER"]) is False


class TestSqlAlchemyEnforcesEnumOnInsert:
    def test_typo_role_via_orm_insert_raises(self, db: Session):
        # The ``Enum(..., validate_strings=True)`` column rejects unknown
        # values at flush time even when the caller went around the service.
        rogue = User(
            name="Rogue",
            email="rogue@example.com",
            password_hash="x",
            role="ADMIM",  # typo
            status="active",
        )
        db.add(rogue)
        with pytest.raises((LookupError, StatementError)):
            db.flush()


class TestRequireRoleAcceptsBothForms:
    def test_factory_accepts_enum_members(self):
        # Smoke: building the dependency with enum members must not raise.
        dep = require_role(Role.ADMINISTRATOR, Role.SUPERVISOR)
        assert callable(dep)

    def test_factory_accepts_raw_strings(self):
        dep = require_role("ADMINISTRATOR", "SUPERVISOR")
        assert callable(dep)

    def test_factory_drops_unknown_entries_silently(self):
        # Typo'd entry must not grant or break the dependency.
        dep = require_role("ADMIN-TYPO", Role.ADMINISTRATOR)
        assert callable(dep)
