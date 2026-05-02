"""FastAPI dependency-injection helpers for the auth module."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Iterator
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from database.connection import SessionLocal
from database.models import Role, User
from src.auth import repository as repo
from src.auth import security as auth_security
from src.auth.service import RequestContext
from src.core.config import AuthSettings
from src.observability.wazuh import WazuhEmitter

# ``user_sessions.user_agent`` is ``String(512)``. Truncating at the request
# boundary keeps the column constraint enforced consistently and prevents a
# pathological UA header from raising at insert time.
_USER_AGENT_MAX_LENGTH = 512

_bearer_scheme = HTTPBearer(auto_error=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@lru_cache(maxsize=1)
def get_auth_settings() -> AuthSettings:
    return AuthSettings()


@lru_cache(maxsize=1)
def get_jwt_secret() -> str:
    return auth_security.resolve_jwt_secret(get_auth_settings())


@lru_cache(maxsize=1)
def get_wazuh_emitter() -> WazuhEmitter:
    """Process-wide SIEM emitter. Configured via SIEM_* env vars."""
    return WazuhEmitter()


def get_request_context(request: Request) -> RequestContext:
    """Build the audit/auth context for a request, with field-level validation.

    IP: parsed via :func:`ipaddress.ip_address` (handles v4 and v6); on parse
    failure the ip is set to ``None`` instead of failing the request — a
    malformed forwarded header should never DoS the auth flow, and the audit
    row's ``ip=null`` is itself a clear forensic signal.

    User-Agent: truncated to ``_USER_AGENT_MAX_LENGTH`` to match the column
    constraint on ``user_sessions.user_agent``.
    """
    raw_ip = request.client.host if request.client else None
    try:
        ip: str | None = str(ipaddress.ip_address(raw_ip)) if raw_ip else None
    except ValueError:
        ip = None

    raw_user_agent = request.headers.get("user-agent")
    user_agent = raw_user_agent[:_USER_AGENT_MAX_LENGTH] if raw_user_agent else None

    return RequestContext(ip=ip, user_agent=user_agent)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
    secret: str = Depends(get_jwt_secret),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing_bearer_token")
    try:
        payload = auth_security.decode_access_token(credentials.credentials, settings, secret)
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="access_token_expired") from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_access_token") from exc

    if payload.get("type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_access_token")

    sub = payload.get("sub")
    if not sub:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_access_token")

    # Reject access tokens whose session has been revoked. Without this,
    # logout would not invalidate the still-valid JWT until its TTL expired,
    # leaving /me and other protected endpoints reachable post-logout.
    sid = payload.get("sid")
    if sid is None or repo.get_active_session_by_id(db, int(sid)) is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="session_revoked")

    user = repo.get_user_by_id(db, int(sub))
    if user is None or user.status != "active":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_access_token")
    return user


def require_role(*allowed_roles: Role | str):
    """Dependency factory enforcing RBAC: 401 (unauth) handled upstream, 403 here.

    Accepts both :class:`Role` members and raw strings (#101); unknown / typo'd
    entries are silently dropped so a misspelled allow-list never grants access.
    """
    allowed: set[str] = set()
    for entry in allowed_roles:
        try:
            allowed.add(Role(entry).value if not isinstance(entry, Role) else entry.value)
        except ValueError:
            continue

    def _checker(user: User = Depends(get_current_user)) -> User:
        user_role = user.role.value if isinstance(user.role, Role) else user.role
        if user_role not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")
        return user

    return _checker


def role_iter() -> Iterable[Role]:
    """Iterator over every defined :class:`Role`. Stable order matches enum declaration."""
    return tuple(Role)
