"""notifications table — outgoing notifications log

Issue #109. Adds the NOTIFICACAO table from
``documentation/database/MODELAGEM_BANCO_DADOS.md`` — tracks every
notification dispatched by the system (email | webhook | in_app). Needed
by the notification-dispatch service (#92) and by audit / SLA reporting.

Column-name mapping vs. the modelling document:

    NOTIFICACAO -> notifications
      idNotificacao   -> id
      idDestinatario  -> recipient_user_id  (FK users.id)
      tipo            -> notification_type   (renamed — see below)
      assunto         -> subject
      corpo           -> body
      status          -> status               (pending | sent | failed)
      enviadoEm       -> sent_at
      erro            -> error
      criadoEm        -> created_at

The ``tipo`` column is renamed to ``notification_type`` on both the Python
attribute and the DB column. ``type`` shadows a Python builtin and would
trigger Ruff rules A002/A003 on the model attribute; the rename keeps the
SQLAlchemy idiom clean and the call site readable. This is the only
deviation from MODELAGEM_BANCO_DADOS.md.

The api_worker GRANT profile is full CRUD: notifications transition
through pending → sent / failed (UPDATE) and can be retention-pruned
later (DELETE). Issue #26's permission matrix (migration 0008) defers
per-table GRANTs for #105–#109 to each follow-up migration; this is the
#109 contribution.

Revision ID: 0013_notifications
Revises: 0012_dossiers
Create Date: 2026-05-02 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_notifications"
down_revision: str | Sequence[str] | None = "0012_dossiers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ensure_role_exists() -> None:
    """Mirror of the helper in 0008 — see that migration for rationale."""
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'api_worker') THEN
                CREATE ROLE api_worker LOGIN PASSWORD 'placeholder-set-by-init-roles-sh';
            END IF;
        END
        $$;
        """
    )


def upgrade() -> None:
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("recipient_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("notification_type", sa.String(length=16), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_notifications_recipient_user_id", "notifications", ["recipient_user_id"])

    _ensure_role_exists()
    op.execute("REVOKE ALL ON TABLE notifications FROM api_worker")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE notifications TO api_worker")


def downgrade() -> None:
    op.execute("REVOKE ALL ON TABLE notifications FROM api_worker")
    op.drop_index("ix_notifications_recipient_user_id", table_name="notifications")
    op.drop_table("notifications")
