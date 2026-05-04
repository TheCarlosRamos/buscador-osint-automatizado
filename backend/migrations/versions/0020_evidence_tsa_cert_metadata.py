"""evidences.tsa_cert_* metadata — TSA certificate lifetime tracking

Issue #68. The signing layer (PR #43, #137) records the RFC 3161
TimeStampToken bytes in ``Evidence.tsa_token`` but never extracts the
TSA certificate metadata from them. Without that, there's no way to
know which evidences are about to lose juridical validity when the
certificate behind their timestamp expires.

This migration adds four columns:

    evidences
      + tsa_cert_serial      VARCHAR(64) NULL   -- hex serial of TSA cert
      + tsa_cert_issuer      TEXT NULL          -- distinguished name of issuer
      + tsa_cert_not_after   TIMESTAMPTZ NULL   -- certificate expiry (indexed)
      + tsa_url_used         TEXT NULL          -- TSA endpoint that issued it

Plus an index on ``tsa_cert_not_after`` so the daily expiry monitor
(``src.queue.restamp_tasks.monitor_tsa_cert_expiry``) can ``WHERE``
the column without a sequential scan.

NULL on every existing row is intentional and correct: dev/test
evidences were timestamped via ``mock_timestamp_signature`` whose TSR
carries an empty certificate list, so there's nothing to extract for
them. Real-prod evidences signed before this migration also stay NULL
until the next operator-initiated re-extraction sweep.

Revision ID: 0020_evidence_tsa_cert_metadata
Revises: 0019_sources_table
Create Date: 2026-05-04 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020_evidence_tsa_cert_metadata"
down_revision: str | Sequence[str] | None = "0019_sources_table"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("evidences", sa.Column("tsa_cert_serial", sa.String(length=64), nullable=True))
    op.add_column("evidences", sa.Column("tsa_cert_issuer", sa.Text(), nullable=True))
    op.add_column("evidences", sa.Column("tsa_cert_not_after", sa.DateTime(timezone=True), nullable=True))
    op.add_column("evidences", sa.Column("tsa_url_used", sa.Text(), nullable=True))
    op.create_index(
        "ix_evidences_tsa_cert_not_after",
        "evidences",
        ["tsa_cert_not_after"],
    )


def downgrade() -> None:
    op.drop_index("ix_evidences_tsa_cert_not_after", table_name="evidences")
    op.drop_column("evidences", "tsa_url_used")
    op.drop_column("evidences", "tsa_cert_not_after")
    op.drop_column("evidences", "tsa_cert_issuer")
    op.drop_column("evidences", "tsa_cert_serial")
