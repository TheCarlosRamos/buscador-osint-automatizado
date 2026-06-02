"""Grant UPDATE (person_id) on evidences to api_worker

Migration 0025 added ``evidences.person_id`` but never granted the ETL
worker permission to write it.  The ``evidences`` table is intentionally
restricted to INSERT+SELECT only (0008) with only column-level UPDATE
exceptions (0015 granted ``verification_status``).  The omission causes
every ``src.queue.etl.load`` task to fail with::

    psycopg.errors.InsufficientPrivilege: permission denied for table evidences
    UPDATE evidences SET person_id=... WHERE evidences.id IN (...)

which keeps ETL tasks in a 300 s retry loop, meaning the search never
reaches COMPLETED status and dossier generation is never triggered.

Revision ID: 0033_grant_evidences_person_id_update
Revises: 0032_merge_dossier_audit_heads
Create Date: 2026-05-25 00:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0033_grant_evidences_person_id_update"
down_revision: str | Sequence[str] | None = "0032_merge_dossier_audit_heads"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("GRANT UPDATE (person_id) ON evidences TO api_worker")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (person_id) ON evidences FROM api_worker")
