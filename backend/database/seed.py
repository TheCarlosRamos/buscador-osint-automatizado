"""Standalone, idempotent seeder for the bootstrap administrator user.

Issue #76. Mirrors the behaviour of migration ``0003_seed_bootstrap_admin``
but runs as a CLI script so operators can re-seed an existing deployment
without rolling the migration chain.

Reads ``BOOTSTRAP_ADMIN_EMAIL`` / ``BOOTSTRAP_ADMIN_PASSWORD`` (and the
optional ``BOOTSTRAP_ADMIN_NAME``) from the environment. Fails fast with a
non-zero exit code when either credential is missing — matching the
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


def _read_admin_credentials() -> tuple[str, str, str]:
    email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip()
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    name = os.environ.get("BOOTSTRAP_ADMIN_NAME", "Bootstrap Administrator").strip()

    missing = [k for k, v in (("BOOTSTRAP_ADMIN_EMAIL", email), ("BOOTSTRAP_ADMIN_PASSWORD", password)) if not v]
    if missing:
        raise SeedConfigError(
            f"missing required env var(s): {', '.join(missing)}. "
            "Set them in the shell or in a .env file before running the seeder."
        )
    return email, password, name


def seed_admin_user(session: Session) -> tuple[User, bool]:
    """Idempotent admin upsert.

    Returns ``(user, created)``. ``created`` is ``True`` when the row was just
    inserted, ``False`` when it already existed (idempotent no-op).
    """
    email, password, name = _read_admin_credentials()

    existing = session.query(User).filter(User.email == email).one_or_none()
    if existing is not None:
        logger.info("seed.admin.skip", extra={"email": email, "user_id": existing.id})
        return existing, False

    # Local import: keeps the seeder importable in environments where the
    # auth stack (bcrypt, vault) is unavailable, e.g. data-only test runs.
    from src.auth.security import hash_password  # noqa: PLC0415

    user = User(
        email=email,
        name=name,
        password_hash=hash_password(password),
        role=ADMIN_ROLE,
        status=ADMIN_STATUS,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    logger.info("seed.admin.created", extra={"email": email, "user_id": user.id})
    return user, True


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    try:
        with SessionLocal() as session:
            _, created = seed_admin_user(session)
    except SeedConfigError as exc:
        logger.error("seed.admin.config_error: %s", exc)
        return 2
    except Exception:
        logger.exception("seed.admin.failed")
        return 1

    print("Admin seeded." if created else "Admin already present (idempotent no-op).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
