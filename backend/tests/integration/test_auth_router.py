"""Integration tests for the auth router (FastAPI TestClient + SQLite)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database.connection import Base
from database.models import User
from src.auth import security
from src.auth.dependencies import get_auth_settings, get_db, get_jwt_secret, get_wazuh_emitter
from src.core.config import AuthSettings, SIEMSettings
from src.main import create_app
from src.observability.wazuh import WazuhEmitter

pytestmark = pytest.mark.integration


class _RecordingEmitter(WazuhEmitter):
    """Test double that captures lockout emissions without doing IO."""

    def __init__(self) -> None:
        super().__init__(SIEMSettings(transport="noop"))
        self.calls: list[dict[str, object]] = []

    def emit_account_lockout(self, **kwargs: object) -> None:  # type: ignore[override]
        self.calls.append(kwargs)


@pytest.fixture
def app_with_sqlite() -> Iterator[tuple[TestClient, sessionmaker, _RecordingEmitter]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)

    def _override_get_db() -> Iterator[Session]:
        session = SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    test_settings = AuthSettings(
        jwt_secret_key="integration-test-secret",
        access_token_ttl_minutes=15,
        refresh_token_ttl_hours=8,
        failed_login_threshold=5,
        lockout_minutes=15,
    )

    recording_emitter = _RecordingEmitter()

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_auth_settings] = lambda: test_settings
    app.dependency_overrides[get_jwt_secret] = lambda: test_settings.jwt_secret_key
    app.dependency_overrides[get_wazuh_emitter] = lambda: recording_emitter

    client = TestClient(app)
    try:
        yield client, SessionLocal, recording_emitter
    finally:
        client.close()
        engine.dispose()


def _seed_user(
    session_factory: sessionmaker,
    *,
    email: str,
    password: str,
    role: str,
    status: str = "active",
) -> int:
    session = session_factory()
    try:
        user = User(
            name=f"User {role}",
            email=email,
            password_hash=security.hash_password(password),
            role=role,
            status=status,
        )
        session.add(user)
        session.commit()
        return user.id
    finally:
        session.close()


def test_login_refresh_logout_happy_path(app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter]) -> None:
    client, SessionLocal, _ = app_with_sqlite
    user_id = _seed_user(SessionLocal, email="alice@pcdf.example.com", password="strong-pass-1", role="INVESTIGATOR")

    # Login
    resp = client.post("/api/auth/login", json={"email": "alice@pcdf.example.com", "password": "strong-pass-1"})
    assert resp.status_code == 200
    pair = resp.json()
    assert pair["token_type"] == "bearer"
    access = pair["access_token"]
    refresh = pair["refresh_token"]

    # /me
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert me.status_code == 200
    assert me.json() == {
        "id": user_id,
        "email": "alice@pcdf.example.com",
        "name": "User INVESTIGATOR",
        "role": "INVESTIGATOR",
    }

    # Refresh — rotates BOTH access and refresh, and revokes the prior session
    refreshed = client.post("/api/auth/refresh", json={"refresh_token": refresh})
    assert refreshed.status_code == 200
    new_access = refreshed.json()["access_token"]
    new_refresh = refreshed.json()["refresh_token"]
    assert new_refresh != refresh
    assert new_access != access

    # Old refresh now invalid
    stale = client.post("/api/auth/refresh", json={"refresh_token": refresh})
    assert stale.status_code == 401

    # The prior access token is bound to the revoked session and must also be
    # rejected — without this, logout would not invalidate any access token
    # issued before the most recent login (regression for @brenob6 review).
    me_with_old = client.get("/api/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert me_with_old.status_code == 401

    # Logout uses the current (rotated) access token
    logout = client.post(
        "/api/auth/logout",
        json={"refresh_token": new_refresh},
        headers={"Authorization": f"Bearer {new_access}"},
    )
    assert logout.status_code == 204

    # Refresh after logout returns 401
    after = client.post("/api/auth/refresh", json={"refresh_token": new_refresh})
    assert after.status_code == 401

    # /me with the post-logout access token must also be rejected
    me_post_logout = client.get("/api/auth/me", headers={"Authorization": f"Bearer {new_access}"})
    assert me_post_logout.status_code == 401
    assert me_post_logout.json()["detail"] == "session_revoked"


def test_login_wrong_password_returns_401(app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter]) -> None:
    client, SessionLocal, _ = app_with_sqlite
    _seed_user(SessionLocal, email="bob@pcdf.example.com", password="strong-pass-1", role="INVESTIGATOR")
    resp = client.post("/api/auth/login", json={"email": "bob@pcdf.example.com", "password": "WRONG"})
    assert resp.status_code == 401
    assert resp.json()["detail"] == "invalid_credentials"


def test_login_locks_after_threshold(app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter]) -> None:
    client, SessionLocal, emitter = app_with_sqlite
    user_id = _seed_user(
        SessionLocal,
        email="carol@pcdf.example.com",
        password="strong-pass-1",
        role="INVESTIGATOR",
    )
    for _ in range(4):
        client.post("/api/auth/login", json={"email": "carol@pcdf.example.com", "password": "WRONG"})
    # Up to the 4th failure the emitter has not fired yet — the lockout
    # transition is only crossed on the 5th attempt.
    assert emitter.calls == []

    locked = client.post("/api/auth/login", json={"email": "carol@pcdf.example.com", "password": "WRONG"})
    assert locked.status_code == 423
    assert locked.json()["detail"] == "account_locked"

    # The emitter is called exactly once at the lockout transition (#83
    # acceptance criterion: alert fires when threshold is crossed).
    assert len(emitter.calls) == 1
    call = emitter.calls[0]
    assert call["user_id"] == user_id
    assert call["email"] == "carol@pcdf.example.com"
    assert call["failed_count"] == 5
    assert call["locked_until"] is not None

    # A subsequent attempt while already locked must NOT re-emit (the
    # transition has already happened — re-firing on every login attempt
    # against a locked account would page-storm the SOC).
    still = client.post("/api/auth/login", json={"email": "carol@pcdf.example.com", "password": "strong-pass-1"})
    assert still.status_code == 423
    assert len(emitter.calls) == 1


def test_protected_endpoint_requires_bearer(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    client, _, _ = app_with_sqlite
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "missing_bearer_token"


def test_protected_endpoint_rejects_invalid_token(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    client, _, _ = app_with_sqlite
    resp = client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-real-jwt"})
    assert resp.status_code == 401


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.parametrize(
    "actor_role, expected_status",
    [
        ("INVESTIGATOR", 403),
        ("SUPERVISOR", 403),
        ("ADMINISTRATOR", 204),
    ],
)
def test_admin_reset_password_rbac_matrix(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
    actor_role: str,
    expected_status: int,
) -> None:
    client, SessionLocal, _ = app_with_sqlite
    actor_email = f"actor-{actor_role.lower()}@pcdf.example.com"
    actor_password = "strong-actor-pass"
    _seed_user(SessionLocal, email=actor_email, password=actor_password, role=actor_role)
    target_id = _seed_user(
        SessionLocal,
        email=f"target-{actor_role}@pcdf.example.com",
        password="old-pass",
        role="INVESTIGATOR",
    )

    access = _login(client, actor_email, actor_password)
    resp = client.post(
        "/api/auth/admin/reset-password",
        headers={"Authorization": f"Bearer {access}"},
        json={
            "target_user_id": target_id,
            "new_password": "new-strong-pass",
            "admin_password_confirmation": actor_password,
        },
    )
    assert resp.status_code == expected_status


@pytest.mark.parametrize(
    "actor_role",
    ["INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR"],
)
def test_me_endpoint_works_for_all_roles(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter], actor_role: str
) -> None:
    client, SessionLocal, _ = app_with_sqlite
    email = f"me-{actor_role.lower()}@pcdf.example.com"
    password = "strong-pass"
    _seed_user(SessionLocal, email=email, password=password, role=actor_role)
    access = _login(client, email, password)
    resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert resp.status_code == 200
    assert resp.json()["role"] == actor_role


def test_admin_reset_password_rejects_wrong_admin_confirmation(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    client, SessionLocal, _ = app_with_sqlite
    admin_email = "admin@pcdf.example.com"
    _seed_user(SessionLocal, email=admin_email, password="admin-strong", role="ADMINISTRATOR")
    target_id = _seed_user(SessionLocal, email="target@pcdf.example.com", password="old-pass", role="INVESTIGATOR")

    access = _login(client, admin_email, "admin-strong")
    resp = client.post(
        "/api/auth/admin/reset-password",
        headers={"Authorization": f"Bearer {access}"},
        json={
            "target_user_id": target_id,
            "new_password": "new-strong-pass",
            "admin_password_confirmation": "WRONG",
        },
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "admin_password_invalid"


# ----------------------------------------------------------------------------
# Issue #71 follow-up — admin user-management endpoints
# (POST /admin/users, PATCH /admin/users/{user_id}/status).
# ----------------------------------------------------------------------------


def _seed_admin_and_login(
    session_factory: sessionmaker,
    client: TestClient,
    *,
    role: str = "ADMINISTRATOR",
    email: str = "admin-actor@pcdf.example.com",
    password: str = "admin-strong-1",
) -> str:
    _seed_user(session_factory, email=email, password=password, role=role)
    return _login(client, email, password)


@pytest.mark.parametrize(
    "actor_role, expected_status",
    [
        ("INVESTIGATOR", 403),
        ("SUPERVISOR", 403),
        ("ADMINISTRATOR", 201),
    ],
)
def test_admin_create_user_rbac_matrix(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
    actor_role: str,
    expected_status: int,
) -> None:
    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(
        SessionLocal,
        client,
        role=actor_role,
        email=f"actor-create-{actor_role.lower()}@pcdf.example.com",
    )
    resp = client.post(
        "/api/auth/admin/users",
        headers={"Authorization": f"Bearer {access}"},
        json={
            "name": "New Investigator",
            "email": f"new-{actor_role}@pcdf.example.com",
            "plain_password": "strong-pass-1",
            "role": "INVESTIGATOR",
        },
    )
    assert resp.status_code == expected_status
    if expected_status == 201:
        body = resp.json()
        assert body["email"] == f"new-{actor_role}@pcdf.example.com"
        assert body["role"] == "INVESTIGATOR"
        assert body["id"] > 0


def test_admin_create_user_duplicate_email_returns_409(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(SessionLocal, client)
    body = {
        "name": "Dup",
        "email": "dup@pcdf.example.com",
        "plain_password": "strong-pass-1",
        "role": "INVESTIGATOR",
    }
    first = client.post("/api/auth/admin/users", headers={"Authorization": f"Bearer {access}"}, json=body)
    assert first.status_code == 201

    second = client.post("/api/auth/admin/users", headers={"Authorization": f"Bearer {access}"}, json=body)
    assert second.status_code == 409
    assert second.json()["detail"] == "email_already_exists"


def test_admin_create_user_invalid_role_returns_422(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    """Pydantic ``Literal`` catches typos at the API boundary — the (B)
    follow-up issue closes the same gap at the service layer."""
    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(SessionLocal, client)
    resp = client.post(
        "/api/auth/admin/users",
        headers={"Authorization": f"Bearer {access}"},
        json={
            "name": "Typo",
            "email": "typo@pcdf.example.com",
            "plain_password": "strong-pass-1",
            "role": "ADMIM",
        },
    )
    assert resp.status_code == 422


def test_admin_update_user_status_happy_path_blocks_subsequent_login(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(SessionLocal, client)
    target_id = _seed_user(
        SessionLocal,
        email="target-soft-delete@pcdf.example.com",
        password="strong-pass-1",
        role="INVESTIGATOR",
    )

    resp = client.patch(
        f"/api/auth/admin/users/{target_id}/status",
        headers={"Authorization": f"Bearer {access}"},
        json={"status": "inactive"},
    )
    assert resp.status_code == 200
    assert resp.json()["id"] == target_id

    blocked = client.post(
        "/api/auth/login",
        json={"email": "target-soft-delete@pcdf.example.com", "password": "strong-pass-1"},
    )
    assert blocked.status_code == 403
    assert blocked.json()["detail"] == "account_disabled"


def test_admin_update_user_status_unknown_user_returns_404(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(SessionLocal, client)
    resp = client.patch(
        "/api/auth/admin/users/999999/status",
        headers={"Authorization": f"Bearer {access}"},
        json={"status": "inactive"},
    )
    assert resp.status_code == 404
    assert resp.json()["detail"] == "user_not_found"


@pytest.mark.parametrize(
    "actor_role, expected_status",
    [
        ("INVESTIGATOR", 403),
        ("SUPERVISOR", 403),
        ("ADMINISTRATOR", 200),
    ],
)
def test_admin_update_user_status_rbac_matrix(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
    actor_role: str,
    expected_status: int,
) -> None:
    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(
        SessionLocal,
        client,
        role=actor_role,
        email=f"actor-status-{actor_role.lower()}@pcdf.example.com",
    )
    target_id = _seed_user(
        SessionLocal,
        email=f"target-status-{actor_role}@pcdf.example.com",
        password="strong-pass-1",
        role="INVESTIGATOR",
    )

    resp = client.patch(
        f"/api/auth/admin/users/{target_id}/status",
        headers={"Authorization": f"Bearer {access}"},
        json={"status": "suspended"},
    )
    assert resp.status_code == expected_status


def test_admin_update_user_status_invalid_status_returns_422(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    """Pydantic ``Literal`` catches the invalid value at the API boundary;
    the service-layer ``ValueError("invalid_status")`` mapped to 400 only
    fires for callers that bypass the schema (defense in depth)."""
    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(SessionLocal, client)
    target_id = _seed_user(
        SessionLocal,
        email="target-bad-status@pcdf.example.com",
        password="strong-pass-1",
        role="INVESTIGATOR",
    )
    resp = client.patch(
        f"/api/auth/admin/users/{target_id}/status",
        headers={"Authorization": f"Bearer {access}"},
        json={"status": "banned"},
    )
    assert resp.status_code == 422


# ----------------------------------------------------------------------------
# Issue #178 — GET /api/auth/admin/users (paginated list).
# ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "actor_role, expected_status",
    [
        ("INVESTIGATOR", 403),
        ("SUPERVISOR", 403),
        ("ADMINISTRATOR", 200),
    ],
)
def test_admin_list_users_rbac_matrix(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
    actor_role: str,
    expected_status: int,
) -> None:
    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(
        SessionLocal,
        client,
        role=actor_role,
        email=f"actor-list-{actor_role.lower()}@pcdf.example.com",
    )
    resp = client.get(
        "/api/auth/admin/users",
        headers={"Authorization": f"Bearer {access}"},
    )
    assert resp.status_code == expected_status


def test_admin_list_users_writes_access_denied_audit_for_non_admin(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    from database.models import AuditLog  # noqa: PLC0415

    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(
        SessionLocal,
        client,
        role="INVESTIGATOR",
        email="actor-denied@pcdf.example.com",
    )
    resp = client.get(
        "/api/auth/admin/users",
        headers={"Authorization": f"Bearer {access}"},
    )
    assert resp.status_code == 403

    s = SessionLocal()
    try:
        denied = s.query(AuditLog).filter(AuditLog.action == "users.access_denied").all()
        assert len(denied) == 1
        assert denied[0].payload["requester_role"] == "INVESTIGATOR"
        assert denied[0].payload["endpoint"] == "GET /api/auth/admin/users"
    finally:
        s.close()


def test_admin_list_users_response_excludes_password_hash(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(SessionLocal, client)
    _seed_user(
        SessionLocal,
        email="probe-target@pcdf.example.com",
        password="strong-pass-1",
        role="INVESTIGATOR",
    )

    resp = client.get(
        "/api/auth/admin/users",
        headers={"Authorization": f"Bearer {access}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] >= 2
    for item in body["items"]:
        assert "password_hash" not in item
        # The fields the admin needs at a glance ARE present.
        assert "last_login_at" in item
        assert "failed_login_count" in item
        assert "locked_until" in item


def test_admin_list_users_filters_by_email_substring_and_role(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(SessionLocal, client)
    _seed_user(
        SessionLocal,
        email="alpha-inv@pcdf.example.com",
        password="strong-pass-1",
        role="INVESTIGATOR",
    )
    _seed_user(
        SessionLocal,
        email="alpha-sup@pcdf.example.com",
        password="strong-pass-1",
        role="SUPERVISOR",
    )

    resp = client.get(
        "/api/auth/admin/users?email=alpha&role=INVESTIGATOR",
        headers={"Authorization": f"Bearer {access}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["items"][0]["email"] == "alpha-inv@pcdf.example.com"


def test_admin_list_users_writes_users_list_viewed_audit_row(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    from database.models import AuditLog  # noqa: PLC0415

    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(SessionLocal, client)

    resp = client.get(
        "/api/auth/admin/users?role=ADMINISTRATOR",
        headers={"Authorization": f"Bearer {access}"},
    )
    assert resp.status_code == 200

    s = SessionLocal()
    try:
        rows = s.query(AuditLog).filter(AuditLog.action == "users.list_viewed").all()
        assert len(rows) == 1
        payload = rows[0].payload
        assert payload["filters"]["role"] == "ADMINISTRATOR"
        assert payload["page"] == 1
    finally:
        s.close()


def test_admin_list_users_pagination_envelope_shape(
    app_with_sqlite: tuple[TestClient, sessionmaker, _RecordingEmitter],
) -> None:
    client, SessionLocal, _ = app_with_sqlite
    access = _seed_admin_and_login(SessionLocal, client)
    for i in range(3):
        _seed_user(
            SessionLocal,
            email=f"page-{i}@pcdf.example.com",
            password="strong-pass-1",
            role="INVESTIGATOR",
        )

    resp = client.get(
        "/api/auth/admin/users?page=1&page_size=2",
        headers={"Authorization": f"Bearer {access}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["page"] == 1
    assert body["page_size"] == 2
    assert len(body["items"]) == 2
