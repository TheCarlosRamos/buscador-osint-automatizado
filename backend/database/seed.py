"""Standalone, idempotent seeder for the bootstrap administrator user.

Issue #76. Mirrors the behaviour of migration ``0003_seed_bootstrap_admin``
but runs as a CLI script so operators can re-seed an existing deployment
without rolling the migration chain.

Reads ``BOOTSTRAP_ADMIN_EMAIL`` / ``BOOTSTRAP_ADMIN_PASSWORD`` (and the
optional ``BOOTSTRAP_ADMIN_NAME``) from the environment. Set
``BOOTSTRAP_ADMIN_RESET_PASSWORD=true`` when a local/dev environment needs to
force the configured password onto an already-created admin row. Fails fast
with a non-zero exit code when either credential is missing — matching the
"never hardcode credentials" rule in CLAUDE.md.

Usage::

    POSTGRES_HOST=... POSTGRES_USER=... POSTGRES_PASSWORD=... POSTGRES_DB=... \
    BOOTSTRAP_ADMIN_EMAIL=admin@example.com \
    BOOTSTRAP_ADMIN_PASSWORD=... \
    python -m database.seed
"""

from __future__ import annotations

import logging
import os
import sys

from sqlalchemy.orm import Session

from database.connection import SessionLocal
from database.models import User

logger = logging.getLogger("database.seed")

ADMIN_ROLE = "ADMINISTRATOR"
ADMIN_STATUS = "active"


class SeedConfigError(RuntimeError):
    """Raised when the seeder is missing required env vars."""


def _env_flag(name: str, *, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _read_admin_credentials() -> tuple[str, str, str, bool]:
    email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip()
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    name = os.environ.get("BOOTSTRAP_ADMIN_NAME", "Bootstrap Administrator").strip()
    reset_password = _env_flag("BOOTSTRAP_ADMIN_RESET_PASSWORD")

    missing = [k for k, v in (("BOOTSTRAP_ADMIN_EMAIL", email), ("BOOTSTRAP_ADMIN_PASSWORD", password)) if not v]
    if missing:
        raise SeedConfigError(
            f"missing required env var(s): {', '.join(missing)}. "
            "Set them in the shell or in a .env file before running the seeder."
        )
    return email, password, name, reset_password


def seed_admin_user(session: Session) -> tuple[User, bool, bool]:
    """Idempotent admin upsert.

    Returns ``(user, created, updated)``. ``created`` is ``True`` when the row
    was inserted; ``updated`` is ``True`` when reset mode refreshed an existing
    admin password/status.
    """
    email, password, name, reset_password = _read_admin_credentials()

    existing = session.query(User).filter(User.email == email).one_or_none()
    if existing is not None:
        if not reset_password:
            logger.info("seed.admin.skip", extra={"email": email, "user_id": existing.id})
            return existing, False, False

        existing.password_hash = _hash_password(password)
        existing.name = name or existing.name
        existing.role = ADMIN_ROLE
        existing.status = ADMIN_STATUS
        session.commit()
        session.refresh(existing)
        logger.info("seed.admin.updated", extra={"email": email, "user_id": existing.id})
        return existing, False, True

    user = User(
        email=email,
        name=name,
        password_hash=_hash_password(password),
        role=ADMIN_ROLE,
        status=ADMIN_STATUS,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    logger.info("seed.admin.created", extra={"email": email, "user_id": user.id})
    return user, True, False


# Local import in a helper: keeps the seeder importable in environments where
# the auth stack (bcrypt, vault) is unavailable, e.g. data-only test runs.
def _hash_password(password: str) -> str:
    from src.auth.security import hash_password  # noqa: PLC0415

    return hash_password(password)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    try:
        with SessionLocal() as session:
            _, created, updated = seed_admin_user(session)
    except SeedConfigError as exc:
        logger.error("seed.admin.config_error: %s", exc)
        return 2
    except Exception:
        logger.exception("seed.admin.failed")
        return 1

    if created:
        print("Admin seeded.")
    elif updated:
        print("Admin already present; password/status refreshed.")
    else:
        print("Admin already present (idempotent no-op).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
