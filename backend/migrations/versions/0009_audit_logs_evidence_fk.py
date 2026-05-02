"""audit_logs.evidence_id FK column

Issue #75 (audit-trail service). Adds the optional ``evidence_id`` foreign
key column on ``audit_logs`` so the new audit service can record the
chain-of-custody link directly on the row instead of stuffing it into the
JSON payload — the issue's acceptance criterion ("vínculo de chave
estrangeira com a tabela EVIDENCIA") explicitly requires an FK, not a JSON
field.

Notes:

- ``audit_logs`` is partitioned (#26-C / #104). Postgres 12+ propagates an
  ``ALTER TABLE ... ADD COLUMN`` and the matching FK constraint to every
  child partition automatically — no per-partition handling needed.
- The append-only trigger from #26-B (#103 / #120) only fires on row-level
  ``UPDATE`` / ``DELETE``. ``ALTER TABLE`` is DDL and does not trip the
  trigger, so no ``audit_log.allow_writes`` bypass is required for the
  migration itself.
- The FK is ``ON DELETE SET NULL``: when an evidence row is itself purged
  (post-retention, manual takedown, etc.) the audit history survives — we
  just lose the back-reference. Hard-deleting the audit row is forbidden
  by the trigger anyway.

Revision ID: 0009_audit_logs_evidence_fk
Revises: 0008_api_worker_grants
Create Date: 2026-05-02 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_audit_logs_evidence_fk"
down_revision: str | Sequence[str] | None = "0008_api_worker_grants"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("audit_logs", sa.Column("evidence_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_audit_logs_evidence_id",
        "audit_logs",
        "evidences",
        ["evidence_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_audit_logs_evidence_id", "audit_logs", ["evidence_id"])
    op.execute("GRANT SELECT, INSERT ON audit_logs TO api_worker")


def downgrade() -> None:
    op.drop_index("ix_audit_logs_evidence_id", table_name="audit_logs")
    op.drop_constraint("fk_audit_logs_evidence_id", "audit_logs", type_="foreignkey")
    op.drop_column("audit_logs", "evidence_id")
