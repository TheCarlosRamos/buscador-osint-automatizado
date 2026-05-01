"""FastAPI dependency-injection helpers for the auth module."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from database.connection import SessionLocal
from database.models import User
from src.auth import repository as repo
from src.auth import security as auth_security
from src.auth.service import RequestContext
from src.core.config import AuthSettings
from src.observability.wazuh import WazuhEmitter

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
    client_ip = request.client.host if request.client else None
    return RequestContext(ip=client_ip, user_agent=request.headers.get("user-agent"))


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


def require_role(*allowed_roles: str):
    """Dependency factory enforcing RBAC: 401 (unauth) handled upstream, 403 here."""
    allowed: frozenset[str] = frozenset(allowed_roles)

    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")
        return user

    return _checker


def role_iter() -> Iterable[str]:
    return ("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR")
