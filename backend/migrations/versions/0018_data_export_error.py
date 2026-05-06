"""data_exports.error column — capture failure reason on async export builds

Issue #92. The :class:`DataExport` row tracks a long-running LGPD packet build
(see ``backend/src/exportacao/service.py``). When the builder fails, the
service needs a dedicated text column to persist the reason so investigators
and auditors can triage without spelunking through worker logs. The existing
``scope`` JSONB is the *request* payload; conflating it with error metadata
would muddy that contract and break consumers that read ``scope`` for
reproducibility.

Schema:

    data_exports
      + error  TEXT NULL   -- failure reason set by registrar_erro_exportacao

Mirrors :class:`Notification.error` (migration 0013_notifications) and
:class:`TemporaryCollectionResult.last_error` (migration 0007_lifecycle_tables)
— same Text-nullable shape so the service layer can reuse the same idiom.

Revision ID: 0018_data_export_error
Revises: 0017_person_links
Create Date: 2026-05-04 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_data_export_error"
down_revision: str | Sequence[str] | None = "0017_person_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("data_exports", sa.Column("error", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("data_exports", "error")
