"""teams catalogue + users.team_id for SUPERVISOR team-scope RBAC

Adds the schema piece that #163 needs to refine SUPERVISOR scope from
"sees everything" to "sees only investigators on the same team". The
column is nullable so legacy users keep working until backfilled; the
service layer treats SUPERVISOR with ``team_id IS NULL`` as defensively
empty (issue #163 acceptance criterion).

    teams
      + id          INTEGER PK
      + name        VARCHAR(255) UNIQUE NOT NULL
      + created_at  TIMESTAMPTZ NOT NULL DEFAULT now()

    users
      + team_id     INTEGER NULL FK teams(id) ON DELETE SET NULL (indexed)

Revision ID: 0022_teams_and_user_team_id
Revises: 0021_inquiry_audit_dld_columns
Create Date: 2026-05-05 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022_teams_and_user_team_id"
down_revision: str | Sequence[str] | None = "0021_inquiry_audit_dld_columns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "teams",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("name", name="uq_teams_name"),
    )

    op.add_column(
        "users",
        sa.Column(
            "team_id",
            sa.Integer(),
            sa.ForeignKey("teams.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_users_team_id", "users", ["team_id"])


def downgrade() -> None:
    op.drop_index("ix_users_team_id", table_name="users")
    op.drop_column("users", "team_id")
    op.drop_table("teams")
