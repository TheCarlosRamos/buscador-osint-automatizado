"""Database access for User and UserSession.

All queries use SQLAlchemy bind parameters — no f-string SQL.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from database.models import AuditLog, User, UserSession


class UserAlreadyExistsError(ValueError):
    """Raised by ``create_user`` when the email is already registered.

    Subclasses ``ValueError`` per #71 spec ("exceções genéricas do Python").
    The router maps this to HTTP 409.
    """


# Whitelist of values accepted by ``users.status`` at the application layer.
# Pydantic ``Literal[...]`` already enforces this at the API boundary; this
# constant is the service-layer guard for non-HTTP callers (CLI, Celery).
# A future migration may promote this to a Postgres ENUM (tracked in #71's
# follow-up Role-enum issue, applied to ``users.role`` as well).
ALLOWED_USER_STATUSES: frozenset[str] = frozenset({"active", "inactive", "suspended"})


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.execute(select(User).where(User.email == email)).scalar_one_or_none()


def get_user_by_id(db: Session, user_id: int) -> User | None:
    return db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()


def create_user(
    db: Session,
    *,
    name: str,
    email: str,
    password_hash: str,
    role: str,
    status: str = "active",
) -> User:
    """Insert a new user. Raises :class:`UserAlreadyExistsError` on duplicate email.

    The pre-check via :func:`get_user_by_email` produces a clean Python
    exception at the service layer; the DB unique constraint on ``users.email``
    is the safety net for races. Hashing is the caller's responsibility — see
    :func:`src.auth.service.create_user` for the password-hashing wrapper.
    """
    if get_user_by_email(db, email) is not None:
        raise UserAlreadyExistsError(email)

    user = User(
        name=name,
        email=email,
        password_hash=password_hash,
        role=role,
        status=status,
    )
    db.add(user)
    db.flush()
    return user


def update_user_password(db: Session, user_id: int, new_hash: str) -> None:
    db.execute(update(User).where(User.id == user_id).values(password_hash=new_hash, updated_at=datetime.now(UTC)))


def update_user_status(db: Session, user_id: int, status: str) -> User | None:
    """Soft-delete primitive: flip ``status`` (e.g. ``"active"`` → ``"inactive"``).

    Setting ``status != "active"`` blocks subsequent logins because
    :func:`src.auth.service.authenticate_user` rejects non-active accounts at
    the credentials-check stage. Returns the refreshed user, or ``None`` if
    no row matched ``user_id``.
    """
    result = db.execute(update(User).where(User.id == user_id).values(status=status, updated_at=datetime.now(UTC)))
    if (result.rowcount or 0) == 0:
        return None
    user = get_user_by_id(db, user_id)
    if user is not None:
        db.refresh(user)
    return user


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


def revoke_session_by_id(db: Session, session_id: int) -> bool:
    """Idempotent: returns True if a row was revoked, False if not found / already revoked.

    Mirrors :func:`revoke_session_by_token_hash` but keys on the session
    primary key — useful for admin tooling that has the session id but not
    the (one-way-hashed) refresh token.
    """
    result = db.execute(
        update(UserSession)
        .where(
            UserSession.id == session_id,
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
