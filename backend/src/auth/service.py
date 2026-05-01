"""Business logic for authentication: login, refresh, logout, admin reset.

Errors are raised as :class:`AuthError` so the router can map them to HTTP
status codes without leaking internals.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy.orm import Session

from database.models import User
from src.auth import repository as repo
from src.auth import security
from src.auth.schemas import TokenPair
from src.core.config import AuthSettings
from src.observability.wazuh import WazuhEmitter

logger = structlog.get_logger(__name__)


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

    access_token, expires_in = security.create_access_token(user.id, user.role, session.id, settings, secret)

    return TokenPair(access_token=access_token, refresh_token=refresh_token, expires_in=expires_in)


def login(
    db: Session,
    email: str,
    password: str,
    settings: AuthSettings,
    secret: str,
    ctx: RequestContext,
    emitter: WazuhEmitter,
) -> TokenPair:
    user = repo.get_user_by_email(db, email)

    if user is None:
        repo.write_audit(
            db,
            actor="anonymous",
            action="login_failed",
            payload={"email": email, "reason": "unknown_email", "ip": ctx.ip, "user_agent": ctx.user_agent},
        )
        raise AuthError("invalid_credentials", status_code=401)

    if user.status != "active":
        repo.write_audit(
            db,
            actor=f"user:{user.id}",
            action="login_failed",
            payload={"reason": "account_disabled", "ip": ctx.ip, "user_agent": ctx.user_agent},
            entity_type="User",
            entity_id=str(user.id),
        )
        raise AuthError("account_disabled", status_code=403)

    if _is_locked(user):
        repo.write_audit(
            db,
            actor=f"user:{user.id}",
            action="login_failed",
            payload={"reason": "account_locked", "ip": ctx.ip, "user_agent": ctx.user_agent},
            entity_type="User",
            entity_id=str(user.id),
        )
        raise AuthError("account_locked", status_code=423)

    if not security.verify_password(password, user.password_hash):
        locked = repo.record_failed_login(db, user, settings.failed_login_threshold, settings.lockout_minutes)
        repo.write_audit(
            db,
            actor=f"user:{user.id}",
            action="login_failed",
            payload={
                "reason": "wrong_password",
                "failed_count": user.failed_login_count,
                "locked": locked,
                "ip": ctx.ip,
                "user_agent": ctx.user_agent,
            },
            entity_type="User",
            entity_id=str(user.id),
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
    pair = _issue_token_pair(db, user, settings, secret, ctx)
    repo.write_audit(
        db,
        actor=f"user:{user.id}",
        action="login",
        payload={"ip": ctx.ip, "user_agent": ctx.user_agent},
        entity_type="User",
        entity_id=str(user.id),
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
    repo.write_audit(
        db,
        actor=f"user:{user.id}",
        action="refresh",
        payload={"ip": ctx.ip, "user_agent": ctx.user_agent},
        entity_type="User",
        entity_id=str(user.id),
    )
    return pair


def logout(db: Session, refresh_token: str, actor_user_id: int, ctx: RequestContext) -> None:
    """Idempotent: missing or already-revoked tokens still return 204."""
    token_hash = security.hash_refresh_token(refresh_token)
    revoked = repo.revoke_session_by_token_hash(db, token_hash)
    repo.write_audit(
        db,
        actor=f"user:{actor_user_id}",
        action="logout",
        payload={"revoked": revoked, "ip": ctx.ip, "user_agent": ctx.user_agent},
        entity_type="User",
        entity_id=str(actor_user_id),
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
        repo.write_audit(
            db,
            actor=f"user:{admin.id}",
            action="admin_password_reset_denied",
            payload={"target_user_id": target_user_id, "reason": "admin_password_invalid", "ip": ctx.ip},
            entity_type="User",
            entity_id=str(target_user_id),
        )
        raise AuthError("admin_password_invalid", status_code=401)

    target = repo.get_user_by_id(db, target_user_id)
    if target is None:
        raise AuthError("target_user_not_found", status_code=404)

    repo.update_user_password(db, target.id, security.hash_password(new_password))
    repo.revoke_active_sessions(db, target.id)
    repo.write_audit(
        db,
        actor=f"user:{admin.id}",
        action="admin_password_reset",
        payload={"target_user_id": target.id, "ip": ctx.ip, "user_agent": ctx.user_agent},
        entity_type="User",
        entity_id=str(target.id),
    )
    logger.info("admin_password_reset", admin_id=admin.id, target_user_id=target.id)
