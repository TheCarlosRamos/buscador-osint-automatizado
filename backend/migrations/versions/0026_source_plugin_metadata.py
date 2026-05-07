"""sources plugin metadata — supports / requires_role / needs_browser / requires_residential_proxy

Issue #197. The orchestration layer needs to know which scraper
plugins handle which intent types (NAME / CPF / EMAIL / PHONE), what
role gate each plugin enforces (INVESTIGATOR vs SUPERVISOR vs
ADMINISTRATOR), whether the plugin needs the headed-browser queue,
and whether it requires a residential proxy. Today this metadata
lives only on the ``@scraper_plugin`` class decorators inside the
``workers/`` package — backend can't reach it without importing the
worker code (which would drag Playwright + every scraper's deps into
the backend image).

This migration mirrors that metadata onto the ``sources`` table so
backend can filter sources in pure SQL. Workers POST it via
``POST /api/internal/sources/{name}`` on boot (#23 already wires the
endpoint; this migration + #197's PR extend its payload + the model).

    sources
      + supports                    JSONB  NOT NULL DEFAULT '[]'
      + requires_role               VARCHAR(32) NOT NULL DEFAULT 'INVESTIGATOR'
      + needs_browser               BOOLEAN NOT NULL DEFAULT FALSE
      + requires_residential_proxy  BOOLEAN NOT NULL DEFAULT FALSE

The defaults are deliberately conservative: existing Source rows
(loaded before #197 ships) will be ignored by the orchestration
fan-out filter (empty ``supports`` list never matches an intent) and
are ratcheted to the right values on the next worker boot when
``ensure_source_registered`` runs with the new payload.

Revision ID: 0026_source_plugin_metadata
Revises: 0025_evidence_person_id
Create Date: 2026-05-06 02:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_source_plugin_metadata"
down_revision: str | Sequence[str] | None = "0025_evidence_person_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sources",
        sa.Column("supports", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "sources",
        sa.Column(
            "requires_role",
            sa.String(length=32),
            nullable=False,
            server_default="INVESTIGATOR",
        ),
    )
    op.add_column(
        "sources",
        sa.Column("needs_browser", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "sources",
        sa.Column(
            "requires_residential_proxy",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("sources", "requires_residential_proxy")
    op.drop_column("sources", "needs_browser")
    op.drop_column("sources", "requires_role")
    op.drop_column("sources", "supports")
