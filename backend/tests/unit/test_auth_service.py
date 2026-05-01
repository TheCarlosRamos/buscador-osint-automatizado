"""Unit tests for the auth service layer (SQLite in-memory, no FastAPI)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import AuditLog, User, UserSession
from src.auth import security, service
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
