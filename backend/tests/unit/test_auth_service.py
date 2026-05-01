"""Unit tests for the auth service layer (SQLite in-memory, no FastAPI)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import AuditLog, User, UserSession
from src.auth import repository as repo
from src.auth import security, service
from src.auth.repository import UserAlreadyExistsError
from src.auth.service import AuthError, RequestContext
from src.core.config import AuthSettings, SIEMSettings
from src.observability.wazuh import WazuhEmitter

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


@pytest.fixture
def settings() -> AuthSettings:
    return AuthSettings(
        jwt_secret_key="unit-test-secret",
        access_token_ttl_minutes=15,
        refresh_token_ttl_hours=8,
        failed_login_threshold=5,
        lockout_minutes=15,
    )


@pytest.fixture
def ctx() -> RequestContext:
    return RequestContext(ip="127.0.0.1", user_agent="pytest")


@pytest.fixture
def emitter() -> WazuhEmitter:
    """Noop emitter — these unit tests don't assert on SIEM emissions."""
    return WazuhEmitter(SIEMSettings(transport="noop"))


def _make_user(
    db: Session,
    *,
    email: str = "user@example.com",
    password: str = "hunter2-strong",
    role: str = "INVESTIGATOR",
    status: str = "active",
) -> User:
    user = User(
        name="Tester",
        email=email,
        password_hash=security.hash_password(password),
        role=role,
        status=status,
    )
    db.add(user)
    db.flush()
    return user


def test_login_happy_path_returns_token_pair(
    db: Session, settings: AuthSettings, ctx: RequestContext, emitter: WazuhEmitter
) -> None:
    user = _make_user(db)
    pair = service.login(db, user.email, "hunter2-strong", settings, settings.jwt_secret_key, ctx, emitter)
    assert pair.access_token
    assert pair.refresh_token
    assert pair.token_type == "bearer"
    assert pair.expires_in == 15 * 60
    assert db.query(UserSession).filter_by(user_id=user.id, revoked_at=None).count() == 1
    assert db.query(AuditLog).filter_by(action="login").count() == 1


def test_login_unknown_email_raises_invalid_credentials(
    db: Session, settings: AuthSettings, ctx: RequestContext, emitter: WazuhEmitter
) -> None:
    with pytest.raises(AuthError) as excinfo:
        service.login(db, "ghost@example.com", "x", settings, settings.jwt_secret_key, ctx, emitter)
    assert excinfo.value.code == "invalid_credentials"
    assert excinfo.value.status_code == 401


def test_login_wrong_password_increments_counter_and_locks_at_threshold(
    db: Session, settings: AuthSettings, ctx: RequestContext, emitter: WazuhEmitter
) -> None:
    user = _make_user(db)
    for _ in range(settings.failed_login_threshold - 1):
        with pytest.raises(AuthError):
            service.login(db, user.email, "wrong", settings, settings.jwt_secret_key, ctx, emitter)
    db.flush()
    db.refresh(user)
    assert user.failed_login_count == settings.failed_login_threshold - 1
    assert user.locked_until is None

    with pytest.raises(AuthError) as excinfo:
        service.login(db, user.email, "wrong", settings, settings.jwt_secret_key, ctx, emitter)
    assert excinfo.value.code == "account_locked"
    assert excinfo.value.status_code == 423
    db.flush()
    db.refresh(user)
    assert user.locked_until is not None


def test_successful_login_resets_failed_count(
    db: Session, settings: AuthSettings, ctx: RequestContext, emitter: WazuhEmitter
) -> None:
    user = _make_user(db)
    with pytest.raises(AuthError):
        service.login(db, user.email, "wrong", settings, settings.jwt_secret_key, ctx, emitter)
    service.login(db, user.email, "hunter2-strong", settings, settings.jwt_secret_key, ctx, emitter)
    db.refresh(user)
    assert user.failed_login_count == 0
    assert user.last_login_at is not None


def test_login_revokes_prior_active_session(
    db: Session, settings: AuthSettings, ctx: RequestContext, emitter: WazuhEmitter
) -> None:
    user = _make_user(db)
    first = service.login(db, user.email, "hunter2-strong", settings, settings.jwt_secret_key, ctx, emitter)
    second = service.login(db, user.email, "hunter2-strong", settings, settings.jwt_secret_key, ctx, emitter)
    assert first.refresh_token != second.refresh_token
    assert db.query(UserSession).filter_by(user_id=user.id, revoked_at=None).count() == 1


def test_refresh_rotates_token_and_revokes_old(
    db: Session, settings: AuthSettings, ctx: RequestContext, emitter: WazuhEmitter
) -> None:
    user = _make_user(db)
    first = service.login(db, user.email, "hunter2-strong", settings, settings.jwt_secret_key, ctx, emitter)
    second = service.refresh(db, first.refresh_token, settings, settings.jwt_secret_key, ctx)
    assert second.refresh_token != first.refresh_token
    with pytest.raises(AuthError) as excinfo:
        service.refresh(db, first.refresh_token, settings, settings.jwt_secret_key, ctx)
    assert excinfo.value.code == "invalid_refresh_token"


def test_logout_is_idempotent(db: Session, settings: AuthSettings, ctx: RequestContext, emitter: WazuhEmitter) -> None:
    user = _make_user(db)
    pair = service.login(db, user.email, "hunter2-strong", settings, settings.jwt_secret_key, ctx, emitter)
    service.logout(db, pair.refresh_token, user.id, ctx)
    service.logout(db, pair.refresh_token, user.id, ctx)
    assert db.query(UserSession).filter_by(user_id=user.id, revoked_at=None).count() == 0


def test_admin_reset_password_requires_admin_password_confirmation(
    db: Session, settings: AuthSettings, ctx: RequestContext, emitter: WazuhEmitter
) -> None:
    admin = _make_user(db, email="admin@example.com", password="admin-pass-strong", role="ADMINISTRATOR")
    target = _make_user(db, email="target@example.com", password="old-pass-strong")

    with pytest.raises(AuthError) as excinfo:
        service.admin_reset_password(
            db,
            admin=admin,
            target_user_id=target.id,
            new_password="new-pass-strong",
            admin_password_confirmation="WRONG",
            ctx=ctx,
        )
    assert excinfo.value.code == "admin_password_invalid"

    service.admin_reset_password(
        db,
        admin=admin,
        target_user_id=target.id,
        new_password="new-pass-strong",
        admin_password_confirmation="admin-pass-strong",
        ctx=ctx,
    )
    db.refresh(target)
    assert security.verify_password("new-pass-strong", target.password_hash) is True


# ----------------------------------------------------------------------------
# Issue #71 — user services: create_user, update_user_status, authenticate_user,
# revoke_session_by_id, has_role.
# ----------------------------------------------------------------------------


def test_create_user_hashes_password_and_audits(db: Session) -> None:
    user = service.create_user(
        db,
        name="Alice",
        email="alice@pcdf.example.com",
        plain_password="alice-strong-1",
        role="INVESTIGATOR",
        actor="system:bootstrap",
    )
    assert user.id is not None
    assert user.password_hash != "alice-strong-1"
    assert security.verify_password("alice-strong-1", user.password_hash) is True
    assert user.status == "active"

    audit_rows = db.query(AuditLog).filter_by(action="user_created", entity_id=str(user.id)).all()
    assert len(audit_rows) == 1
    # LGPD minimization: payload must NOT carry the email or password.
    assert "email" not in audit_rows[0].payload
    assert "plain_password" not in audit_rows[0].payload
    assert audit_rows[0].payload["role"] == "INVESTIGATOR"


def test_create_user_rejects_duplicate_email(db: Session) -> None:
    service.create_user(
        db,
        name="Bob",
        email="bob@pcdf.example.com",
        plain_password="bob-strong-1",
        role="INVESTIGATOR",
        actor="system:test",
    )
    with pytest.raises(UserAlreadyExistsError):
        service.create_user(
            db,
            name="Bob 2",
            email="bob@pcdf.example.com",
            plain_password="bob-strong-2",
            role="SUPERVISOR",
            actor="system:test",
        )


def test_update_user_status_to_inactive_blocks_login(
    db: Session, settings: AuthSettings, ctx: RequestContext, emitter: WazuhEmitter
) -> None:
    user = _make_user(db, email="carol@example.com")
    db.commit()

    updated = service.update_user_status(db, user.id, "inactive", actor="system:test")
    assert updated.status == "inactive"

    with pytest.raises(AuthError) as excinfo:
        service.login(db, user.email, "hunter2-strong", settings, settings.jwt_secret_key, ctx, emitter)
    assert excinfo.value.code == "account_disabled"
    assert excinfo.value.status_code == 403


def test_update_user_status_unknown_user_raises_value_error(db: Session) -> None:
    with pytest.raises(ValueError, match="user_not_found"):
        service.update_user_status(db, user_id=999_999, new_status="inactive", actor="system:test")


def test_update_user_status_rejects_unknown_status(db: Session) -> None:
    """Service-layer guard for non-HTTP callers (CLI, Celery). Pydantic catches
    this at the API boundary — see test_admin_update_user_status_invalid_status_returns_422."""
    user = _make_user(db, email="grace@example.com")
    db.commit()
    with pytest.raises(ValueError, match="invalid_status"):
        service.update_user_status(db, user_id=user.id, new_status="banned", actor="system:test")


def test_authenticate_user_returns_user_on_happy_path(
    db: Session, settings: AuthSettings, ctx: RequestContext, emitter: WazuhEmitter
) -> None:
    user = _make_user(db, email="dan@example.com")
    db.commit()

    authed = service.authenticate_user(db, user.email, "hunter2-strong", settings, ctx, emitter)
    assert isinstance(authed, User)
    assert authed.id == user.id
    # Happy path resets the failed counter and bumps last_login_at — both are
    # in-memory mutations on the returned user (no commit yet, since this is
    # the validation-only function; service.login adds the flush via
    # _issue_token_pair on the full happy path).
    assert authed.failed_login_count == 0
    assert authed.last_login_at is not None


def test_authenticate_user_wrong_password_raises_invalid_credentials(
    db: Session, settings: AuthSettings, ctx: RequestContext, emitter: WazuhEmitter
) -> None:
    _make_user(db, email="erin@example.com")
    db.commit()

    with pytest.raises(AuthError) as excinfo:
        service.authenticate_user(db, "erin@example.com", "WRONG", settings, ctx, emitter)
    assert excinfo.value.code == "invalid_credentials"
    assert excinfo.value.status_code == 401


def test_revoke_session_by_id_is_idempotent(
    db: Session, settings: AuthSettings, ctx: RequestContext, emitter: WazuhEmitter
) -> None:
    user = _make_user(db, email="frank@example.com")
    db.commit()
    pair = service.login(db, user.email, "hunter2-strong", settings, settings.jwt_secret_key, ctx, emitter)
    db.commit()

    token_hash = security.hash_refresh_token(pair.refresh_token)
    session = repo.get_active_session_by_token_hash(db, token_hash)
    assert session is not None

    assert repo.revoke_session_by_id(db, session.id) is True
    assert repo.revoke_session_by_id(db, session.id) is False  # already revoked
    assert repo.revoke_session_by_id(db, session_id=999_999) is False  # not found


@pytest.mark.parametrize(
    ("user_role", "allowed", "expected"),
    [
        ("INVESTIGATOR", ["INVESTIGATOR"], True),
        ("INVESTIGATOR", ["SUPERVISOR", "ADMINISTRATOR"], False),
        ("SUPERVISOR", ["SUPERVISOR", "ADMINISTRATOR"], True),
        ("ADMINISTRATOR", ["INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR"], True),
        ("ADMINISTRATOR", [], False),
    ],
)
def test_has_role_truth_table(user_role: str, allowed: list[str], expected: bool) -> None:
    user = User(name="X", email="x@x", password_hash="x", role=user_role)
    assert service.has_role(user, allowed) is expected
