"""Business logic for authentication: login, refresh, logout, admin reset.

Errors are raised as :class:`AuthError` so the router can map them to HTTP
status codes without leaking internals.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy.orm import Session

from database.models import Role, User, UserStatus
from src.audit.service import record_audit
from src.auth import repository as repo
from src.auth import security
from src.auth.schemas import TokenPair
from src.core.config import AuthSettings
from src.observability.wazuh import WazuhEmitter

logger = structlog.get_logger(__name__)


class InvalidRoleError(ValueError):
    """Raised by :func:`create_user` when ``role`` is not a valid :class:`Role`.

    Subclasses ``ValueError`` so existing callers that catch ``ValueError``
    keep working. The router maps this to HTTP 400.
    """


class InvalidStatusError(ValueError):
    """Raised by :func:`create_user` / :func:`update_user_status` when ``status``
    is not a valid :class:`UserStatus`.

    Subclasses ``ValueError`` so the existing exception contract
    (``ValueError("invalid_status")``) is preserved for callers that catch
    ``ValueError`` (#125).
    """


def _coerce_role(value: Role | str) -> Role:
    """Accept both raw strings and :class:`Role` members; reject anything else.

    Centralised so :func:`create_user`, :func:`has_role`, and
    :func:`src.auth.dependencies.require_role` share the same coercion rule.
    """
    if isinstance(value, Role):
        return value
    try:
        return Role(value)
    except ValueError as exc:
        raise InvalidRoleError(f"invalid_role: {value!r}") from exc


def _coerce_status(value: UserStatus | str) -> UserStatus:
    """Accept both raw strings and :class:`UserStatus` members; reject the rest.

    Mirrors :func:`_coerce_role` so that :func:`create_user` and
    :func:`update_user_status` share one coercion rule (#125).
    """
    if isinstance(value, UserStatus):
        return value
    try:
        return UserStatus(value)
    except ValueError as exc:
        raise InvalidStatusError(f"invalid_status: {value!r}") from exc


class AuthError(Exception):
    """Auth-layer error with a stable code consumed by the router."""

    def __init__(self, code: str, *, status_code: int) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class RequestContext:
    ip: str | None
    user_agent: str | None


def _aware(dt: datetime | None) -> datetime | None:
    """SQLite drops timezone info on round-trip; reattach UTC for safe comparison."""
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _is_locked(user: User) -> bool:
    locked = _aware(user.locked_until)
    return locked is not None and locked > datetime.now(UTC)


def _issue_token_pair(
    db: Session,
    user: User,
    settings: AuthSettings,
    secret: str,
    ctx: RequestContext,
) -> TokenPair:
    """Mint a fresh access + refresh pair and revoke prior un-revoked sessions.

    The access token is bound to the new session via a ``sid`` claim so that
    revoking the session (logout, or a subsequent login) immediately
    invalidates the access token — without this, the token would remain
    usable for up to 15 minutes after logout.
    """
    refresh_token = security.generate_refresh_token()
    refresh_hash = security.hash_refresh_token(refresh_token)
    expires_at = datetime.now(UTC) + timedelta(hours=settings.refresh_token_ttl_hours)

    repo.revoke_active_sessions(db, user.id)
    session = repo.create_session(
        db,
        user_id=user.id,
        refresh_token_hash=refresh_hash,
        expires_at=expires_at,
        ip=ctx.ip,
        user_agent=ctx.user_agent,
    )
    # Commit before minting the token: the access token carries the session id
    # (sid claim), and /auth/me validates that session against the DB. Without
    # an explicit commit here, FastAPI's get_db generator commits only after the
    # response is sent, creating a race where the client calls /auth/me with a
    # valid token before the session row is visible to other DB connections.
    db.commit()

    access_token, expires_in = security.create_access_token(user.id, user.role, session.id, settings, secret)

    return TokenPair(access_token=access_token, refresh_token=refresh_token, expires_in=expires_in)


def authenticate_user(
    db: Session,
    email: str,
    password: str,
    settings: AuthSettings,
    ctx: RequestContext,
    emitter: WazuhEmitter,
) -> User:
    """Validate credentials + lockout, update ``last_login_at``, return the User.

    Maps to ``autenticar_usuario`` in issue #71. On any validation failure raises
    :class:`AuthError` so the router can map it to the right HTTP status without
    leaking internals. On success, ``user.failed_login_count`` is reset and
    ``last_login_at`` is bumped via :func:`repo.reset_failed_login`.

    The lockout-emit hook for SIEM (#83) fires here at the threshold transition,
    after the durable ``audit_logs`` row is committed.
    """
    user = repo.get_user_by_email(db, email)

    if user is None:
        record_audit(
            db,
            action="login_failed",
            target_table="users",
            ip=ctx.ip,
            user_agent=ctx.user_agent,
            details={"email": email, "reason": "unknown_email"},
        )
        raise AuthError("invalid_credentials", status_code=401)

    if user.status != "active":
        record_audit(
            db,
            user_id=user.id,
            action="login_failed",
            target_table="users",
            target_id=user.id,
            ip=ctx.ip,
            user_agent=ctx.user_agent,
            details={"reason": "account_disabled"},
        )
        raise AuthError("account_disabled", status_code=403)

    if _is_locked(user):
        record_audit(
            db,
            user_id=user.id,
            action="login_failed",
            target_table="users",
            target_id=user.id,
            ip=ctx.ip,
            user_agent=ctx.user_agent,
            details={"reason": "account_locked"},
        )
        raise AuthError("account_locked", status_code=423)

    if not security.verify_password(password, user.password_hash):
        locked = repo.record_failed_login(db, user, settings.failed_login_threshold, settings.lockout_minutes)
        record_audit(
            db,
            user_id=user.id,
            action="login_failed",
            target_table="users",
            target_id=user.id,
            ip=ctx.ip,
            user_agent=ctx.user_agent,
            details={
                "reason": "wrong_password",
                "failed_count": user.failed_login_count,
                "locked": locked,
            },
        )
        # Persist the failed-attempt bookkeeping before raising so the lockout
        # counter and audit row survive the router's HTTPException rollback.
        db.commit()
        if locked:
            emitter.emit_account_lockout(
                user_id=user.id,
                email=user.email,
                ip=ctx.ip,
                user_agent=ctx.user_agent,
                failed_count=user.failed_login_count,
                locked_until=user.locked_until,
            )
            raise AuthError("account_locked", status_code=423)
        raise AuthError("invalid_credentials", status_code=401)

    repo.reset_failed_login(db, user)
    return user


def login(
    db: Session,
    email: str,
    password: str,
    settings: AuthSettings,
    secret: str,
    ctx: RequestContext,
    emitter: WazuhEmitter,
) -> TokenPair:
    user = authenticate_user(db, email, password, settings, ctx, emitter)
    pair = _issue_token_pair(db, user, settings, secret, ctx)
    record_audit(
        db,
        user_id=user.id,
        action="login",
        target_table="users",
        target_id=user.id,
        ip=ctx.ip,
        user_agent=ctx.user_agent,
    )
    logger.info("login_success", user_id=user.id, role=user.role)
    return pair


def refresh(
    db: Session,
    refresh_token: str,
    settings: AuthSettings,
    secret: str,
    ctx: RequestContext,
) -> TokenPair:
    token_hash = security.hash_refresh_token(refresh_token)
    session = repo.get_active_session_by_token_hash(db, token_hash)
    expires = _aware(session.expires_at) if session is not None else None
    if session is None or expires is None or expires <= datetime.now(UTC):
        raise AuthError("invalid_refresh_token", status_code=401)

    user = repo.get_user_by_id(db, session.user_id)
    if user is None or user.status != "active" or _is_locked(user):
        raise AuthError("invalid_refresh_token", status_code=401)

    pair = _issue_token_pair(db, user, settings, secret, ctx)
    record_audit(
        db,
        user_id=user.id,
        action="refresh",
        target_table="users",
        target_id=user.id,
        ip=ctx.ip,
        user_agent=ctx.user_agent,
    )
    return pair


def logout(db: Session, refresh_token: str, actor_user_id: int, ctx: RequestContext) -> None:
    """Idempotent: missing or already-revoked tokens still return 204."""
    token_hash = security.hash_refresh_token(refresh_token)
    revoked = repo.revoke_session_by_token_hash(db, token_hash)
    record_audit(
        db,
        user_id=actor_user_id,
        action="logout",
        target_table="users",
        target_id=actor_user_id,
        ip=ctx.ip,
        user_agent=ctx.user_agent,
        details={"revoked": revoked},
    )


def admin_reset_password(
    db: Session,
    admin: User,
    target_user_id: int,
    new_password: str,
    admin_password_confirmation: str,
    ctx: RequestContext,
) -> None:
    if not security.verify_password(admin_password_confirmation, admin.password_hash):
        record_audit(
            db,
            user_id=admin.id,
            action="admin_password_reset_denied",
            target_table="users",
            target_id=target_user_id,
            ip=ctx.ip,
            user_agent=ctx.user_agent,
            details={"target_user_id": target_user_id, "reason": "admin_password_invalid"},
        )
        raise AuthError("admin_password_invalid", status_code=401)

    target = repo.get_user_by_id(db, target_user_id)
    if target is None:
        raise AuthError("target_user_not_found", status_code=404)

    repo.update_user_password(db, target.id, security.hash_password(new_password))
    repo.revoke_active_sessions(db, target.id)
    record_audit(
        db,
        user_id=admin.id,
        action="admin_password_reset",
        target_table="users",
        target_id=target.id,
        ip=ctx.ip,
        user_agent=ctx.user_agent,
        details={"target_user_id": target.id},
    )
    logger.info("admin_password_reset", admin_id=admin.id, target_user_id=target.id)


def create_user(
    db: Session,
    *,
    name: str,
    email: str,
    plain_password: str,
    role: Role | str,
    actor: str,
    status: UserStatus | str = UserStatus.ACTIVE,
) -> User:
    """Hash password, create active user, audit. Maps to ``create_usuario`` in #71.

    Raises :class:`UserAlreadyExistsError` if ``email`` is already registered;
    the router maps that to HTTP 409. The audit payload deliberately omits the
    email and password (LGPD minimization) — ``entity_id`` carries the user id
    once it's created.

    Raises :class:`InvalidRoleError` when ``role`` is neither a :class:`Role`
    member nor one of its string values (#101), and :class:`InvalidStatusError`
    when ``status`` is not a valid :class:`UserStatus` (#125). Both guard
    non-HTTP callers (CLI, Celery, REPL) from inserting a typo'd value that
    would silently lock the user out of every protected route.
    """
    role_enum = _coerce_role(role)
    status_enum = _coerce_status(status)
    password_hash = security.hash_password(plain_password)
    user = repo.create_user(
        db,
        name=name,
        email=email,
        password_hash=password_hash,
        role=role_enum.value,
        status=status_enum.value,
    )
    record_audit(
        db,
        actor=actor,
        action="user_created",
        target_table="users",
        target_id=user.id,
        ip=None,
        user_agent=None,
        details={"role": role_enum.value, "status": status_enum.value},
    )
    logger.info("user_created", user_id=user.id, role=role_enum.value)
    return user


def update_user_status(
    db: Session,
    user_id: int,
    new_status: UserStatus | str,
    *,
    actor: str,
) -> User:
    """Soft-delete primitive: flip ``status`` (e.g. ``"active"`` → ``"inactive"``).

    Maps to ``update_status_usuario`` in #71. Validates ``new_status`` via
    :func:`_coerce_status` (raises :class:`InvalidStatusError`, a
    ``ValueError`` subclass — preserves the historical
    ``ValueError("invalid_status")`` contract for callers that catch
    ``ValueError``). Raises ``ValueError("user_not_found")`` when ``user_id``
    does not exist. The router maps these to HTTP 400 and 404 respectively
    (Pydantic catches the invalid status at the API boundary as 422 — this
    guard is for non-HTTP callers).
    """
    status_enum = _coerce_status(new_status)
    new_status = status_enum.value

    user = repo.update_user_status(db, user_id, new_status)
    if user is None:
        raise ValueError("user_not_found")

    record_audit(
        db,
        actor=actor,
        action="user_status_changed",
        target_table="users",
        target_id=user.id,
        ip=None,
        user_agent=None,
        details={"new_status": new_status},
    )
    logger.info("user_status_changed", user_id=user.id, new_status=new_status)
    return user


def has_role(user: User, allowed_roles: Iterable[Role | str]) -> bool:
    """Plain-Python RBAC check. Maps to ``has_permission`` in #71.

    Mirrors :func:`src.auth.dependencies.require_role`'s membership check, but
    is callable from anywhere — CLI tools, Celery tasks, tests — without a
    FastAPI request context. Accepts both :class:`Role` members and raw strings
    in ``allowed_roles`` (#101); unknown / typo'd entries are silently dropped
    so a misspelled allow-list never grants access.
    """
    allowed: set[str] = set()
    for entry in allowed_roles:
        try:
            allowed.add(_coerce_role(entry).value)
        except InvalidRoleError:
            continue
    user_role = user.role.value if isinstance(user.role, Role) else user.role
    return user_role in allowed
