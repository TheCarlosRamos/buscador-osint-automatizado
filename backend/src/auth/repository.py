"""Database access for User and UserSession.

All queries use SQLAlchemy bind parameters — no f-string SQL.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from database.models import AuditLog, User, UserSession


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.execute(select(User).where(User.email == email)).scalar_one_or_none()


def get_user_by_id(db: Session, user_id: int) -> User | None:
    return db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()


def update_user_password(db: Session, user_id: int, new_hash: str) -> None:
    db.execute(update(User).where(User.id == user_id).values(password_hash=new_hash, updated_at=datetime.now(UTC)))


def record_failed_login(db: Session, user: User, threshold: int, lockout_minutes: int) -> bool:
    """Increment failed counter; lock account if threshold reached. Returns True if locked.

    The Wazuh alert for the lockout transition is emitted from
    :func:`src.auth.service.login` after ``db.commit()`` so the durable audit
    row exists before the alert fires.
    """
    user.failed_login_count = (user.failed_login_count or 0) + 1
    locked = user.failed_login_count >= threshold
    if locked:
        from datetime import timedelta  # noqa: PLC0415

        user.locked_until = datetime.now(UTC) + timedelta(minutes=lockout_minutes)
    db.add(user)
    return locked


def reset_failed_login(db: Session, user: User) -> None:
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = datetime.now(UTC)
    db.add(user)


def revoke_active_sessions(db: Session, user_id: int) -> None:
    """Single-active-session enforcement: revoke any un-revoked sessions for this user."""
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


def create_session(
    db: Session,
    user_id: int,
    refresh_token_hash: str,
    expires_at: datetime,
    ip: str | None,
    user_agent: str | None,
) -> UserSession:
    session = UserSession(
        user_id=user_id,
        refresh_token_hash=refresh_token_hash,
        expires_at=expires_at,
        ip=ip,
        user_agent=user_agent,
    )
    db.add(session)
    db.flush()
    return session


def get_active_session_by_token_hash(db: Session, token_hash: str) -> UserSession | None:
    return db.execute(
        select(UserSession).where(
            UserSession.refresh_token_hash == token_hash,
            UserSession.revoked_at.is_(None),
        )
    ).scalar_one_or_none()


def get_active_session_by_id(db: Session, session_id: int) -> UserSession | None:
    """Look up a session by primary key, returning None if it has been revoked.

    Used by ``get_current_user`` to invalidate access tokens whose session
    has been revoked (logout, or a subsequent login that displaces the
    prior session).
    """
    return db.execute(
        select(UserSession).where(
            UserSession.id == session_id,
            UserSession.revoked_at.is_(None),
        )
    ).scalar_one_or_none()


def revoke_session_by_token_hash(db: Session, token_hash: str) -> bool:
    """Idempotent: returns True if a row was revoked, False if not found / already revoked."""
    result = db.execute(
        update(UserSession)
        .where(
            UserSession.refresh_token_hash == token_hash,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    )
    return (result.rowcount or 0) > 0


def write_audit(
    db: Session,
    actor: str,
    action: str,
    payload: dict,
    entity_type: str | None = None,
    entity_id: str | None = None,
) -> None:
    db.add(
        AuditLog(
            actor=actor,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            payload=payload,
        )
    )
