"""Password hashing (bcrypt) and JWT helpers.

Resolved configuration is read from :class:`~src.core.config.AuthSettings`,
with the JWT secret optionally sourced from Vault (path ``osint/auth``,
key ``jwt_secret_key``) before falling back to ``AUTH_JWT_SECRET_KEY``.

Uses ``bcrypt`` directly (not passlib) — passlib 1.7.x is incompatible with
bcrypt 5.x, and direct usage gives stable behaviour across versions.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt
import structlog

from src.core.config import AuthSettings
from src.core.vault import VaultClient

logger = structlog.get_logger(__name__)

# bcrypt has a 72-byte hard limit. Pre-hashing keeps the input always <= 64 bytes.
_BCRYPT_ROUNDS = 12


def _prehash(plain: str) -> bytes:
    return hashlib.sha256(plain.encode("utf-8")).digest()


def hash_password(plain: str) -> str:
    salted = bcrypt.hashpw(_prehash(plain), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS))
    return salted.decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(_prehash(plain), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def hash_refresh_token(token: str) -> str:
    """SHA-256 of the refresh token; only the digest is stored in PostgreSQL."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_refresh_token() -> str:
    """URL-safe random token used as the opaque refresh credential."""
    return secrets.token_urlsafe(48)


def resolve_jwt_secret(settings: AuthSettings, vault: VaultClient | None = None) -> str:
    """Vault first, env-var fallback. Empty string in dev triggers a noisy warning."""
    client = vault or VaultClient()
    secrets_data = client.read_secret("osint/auth")
    vault_value = secrets_data.get("jwt_secret_key", "") if secrets_data else ""
    if vault_value:
        return str(vault_value)
    if not settings.jwt_secret_key:
        logger.warning(
            "auth_jwt_secret_missing",
            msg="AUTH_JWT_SECRET_KEY unset and Vault has no value; using insecure dev fallback.",
        )
        return "insecure-dev-only-secret-change-me"  # noqa: S105 - dev fallback only
    return settings.jwt_secret_key


def create_access_token(
    user_id: int,
    role: str,
    session_id: int,
    settings: AuthSettings,
    secret: str,
) -> tuple[str, int]:
    """Returns (token, expires_in_seconds).

    The token carries a ``sid`` (session id) claim so ``get_current_user``
    can short-circuit when the session has been revoked — even if the JWT
    itself has not yet expired. Without this, an access token issued before
    logout would remain usable until its 15-minute TTL.
    """
    now = datetime.now(UTC)
    expires_in = settings.access_token_ttl_minutes * 60
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "sid": session_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_in)).timestamp()),
        "type": "access",
    }
    token = jwt.encode(payload, secret, algorithm=settings.jwt_algorithm)
    return token, expires_in


def decode_access_token(token: str, settings: AuthSettings, secret: str) -> dict[str, Any]:
    """Raises ``jwt.PyJWTError`` on invalid / expired tokens."""
    return jwt.decode(token, secret, algorithms=[settings.jwt_algorithm])
