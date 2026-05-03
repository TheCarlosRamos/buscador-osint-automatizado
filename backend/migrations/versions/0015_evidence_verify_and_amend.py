"""Add verification_status + parent_evidence_id to evidences

Issue #69 — second of two PRs. Two new columns on the ``evidences`` table:

- ``verification_status`` (String(16), nullable, indexed) — written by
  :func:`src.evidence.service.verify_evidence`. Allowed values are
  policed at the service layer: ``NULL`` (never verified) | ``VALID`` |
  ``TAMPERED`` | ``UNVERIFIED``. Tracking it on the row (rather than only
  in the audit log) lets the API answer "what's the latest verdict?"
  without re-running verification.

- ``parent_evidence_id`` (Integer, nullable, FK→evidences.id, indexed,
  ON DELETE SET NULL) — supports the amendment chain mandated by #69 §5:
  when a new document is attached to a dossier, it lands as a NEW
  ``Evidence`` row pointing at the original via this FK. The original
  row is never mutated; its hash + TSA token stay immutable.

Both columns are nullable so existing rows on dev / test databases stay
valid; the service layer fills them on new writes.

GRANTs: api_worker already has ``SELECT, INSERT`` on ``evidences``
(migration 0008). The verify flow needs to UPDATE one column. We use
column-level GRANT to keep the rest of the row immutable from the
api_worker role — the trigger from #26-B + the migration 0008 baseline
forbid blanket UPDATE on ``evidences``. ``parent_evidence_id`` is set at
INSERT time and never updated, so no UPDATE grant is needed for it.

Revision ID: 0015_evidence_verify_and_amend
Revises: 0014_search_creator_inquiry_agent
Create Date: 2026-05-03 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_evidence_verify_and_amend"
down_revision: str | Sequence[str] | None = "0014_search_creator_inquiry_agent"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "evidences",
        sa.Column("verification_status", sa.String(length=16), nullable=True),
    )
    op.create_index("ix_evidences_verification_status", "evidences", ["verification_status"])

    op.add_column(
        "evidences",
        sa.Column(
            "parent_evidence_id",
            sa.Integer(),
            sa.ForeignKey("evidences.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_evidences_parent_evidence_id", "evidences", ["parent_evidence_id"])

    # Column-level UPDATE grant — verify_evidence may toggle
    # verification_status, but no other column on evidences is writable
    # by api_worker (the existing 0008 grants stay in force).
    op.execute("GRANT UPDATE (verification_status) ON evidences TO api_worker")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (verification_status) ON evidences FROM api_worker")

    op.drop_index("ix_evidences_parent_evidence_id", table_name="evidences")
    op.drop_column("evidences", "parent_evidence_id")

    op.drop_index("ix_evidences_verification_status", table_name="evidences")
    op.drop_column("evidences", "verification_status")
