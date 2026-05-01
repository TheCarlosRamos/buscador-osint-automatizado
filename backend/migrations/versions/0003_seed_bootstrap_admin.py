"""seed bootstrap administrator

Idempotent data migration that inserts a single ADMINISTRATOR user when both
``BOOTSTRAP_ADMIN_EMAIL`` and ``BOOTSTRAP_ADMIN_PASSWORD`` env vars are set.
Otherwise this is a no-op so CI / fresh checkouts never fail upgrade.

Re-running the migration after the row already exists is a no-op (ON CONFLICT
DO NOTHING by unique email). Downgrade deletes the row whose email matches
``BOOTSTRAP_ADMIN_EMAIL`` at downgrade time.

Revision ID: 0003_seed_bootstrap_admin
Revises: 0002_add_users_and_user_sessions
Create Date: 2026-04-26 00:00:00.000000

"""

import logging
import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_seed_bootstrap_admin"
down_revision: str | Sequence[str] | None = "0002_add_users_and_user_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.runtime.migration")


def _hash_password(plain: str) -> str:
    from src.auth.security import hash_password  # noqa: PLC0415

    return hash_password(plain)


def upgrade() -> None:
    email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip()
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    name = os.environ.get("BOOTSTRAP_ADMIN_NAME", "Bootstrap Administrator").strip()

    if not email or not password:
        logger.warning(
            "0003_seed_bootstrap_admin: BOOTSTRAP_ADMIN_EMAIL or BOOTSTRAP_ADMIN_PASSWORD "
            "not set; skipping seed (no admin user created)."
        )
        return

    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            INSERT INTO users (name, email, password_hash, status, role)
            VALUES (:name, :email, :password_hash, 'active', 'ADMINISTRATOR')
            ON CONFLICT (email) DO NOTHING
            """
        ),
        {"name": name, "email": email, "password_hash": _hash_password(password)},
    )


def downgrade() -> None:
    email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip()
    if not email:
        return
    bind = op.get_bind()
    bind.execute(sa.text("DELETE FROM users WHERE email = :email"), {"email": email})
