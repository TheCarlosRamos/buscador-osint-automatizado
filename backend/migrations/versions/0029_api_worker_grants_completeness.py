"""api_worker grants completeness for tables created after 0008

Issue #258. Migration 0008 grants per-table privileges on the schema as it
existed at that revision. Several tables created in later migrations
(0010-0028) were never granted to ``api_worker`` because:

1. ``init_roles.sql`` sets ``ALTER DEFAULT PRIVILEGES`` for future objects,
   but on at least one observed checkout it didn't propagate (separately
   tracked in #260).
2. Migrations 0019 (sources) and 0022 (teams) inline their own grants but
   the rest do not.

This migration grants the API runtime role what it needs to drive the
search → ETL → dossier flow, plus re-asserts ``ALTER DEFAULT PRIVILEGES``
so future tables inherit grants regardless of #260.

Bundled with the fix: a one-shot ``UPDATE users SET status = LOWER(status)``
to normalize any rows manually fixed to uppercase before #257 corrected
``UserStatus`` SAEnum to use ``values_callable``. Idempotent — no-op when
all rows are already lowercase.

TODO(#258 follow-up): tighten per-table least-privilege classification.
This migration grants SELECT/INSERT/UPDATE on every operational table for
simplicity; some (e.g. ``notifications``) may want INSERT/SELECT only,
others (``person_links``, ``evidence_persons``) may need DELETE for
cascade pruning. Refining the matrix is non-blocking.

Revision ID: 0029_api_worker_grants_completeness
Revises: 0028_source_consecutive_failures
Create Date: 2026-05-08 00:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0029_api_worker_grants_completeness"
down_revision: str | Sequence[str] | None = "0028_source_consecutive_failures"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Tables created in 0010-0028 that lack explicit api_worker grants in their
# own migration files (sources / teams already grant in 0019 / 0022).
_OPERATIONAL_RW_TABLES = [
    "search_criteria",  # 0010
    "collection_results",  # 0011
    "dossiers",  # 0012
    "notifications",  # 0013
    "person_links",  # 0017
    "scraper_health_history",  # 0024
    "evidence_persons",  # 0027
]


def upgrade() -> None:
    for table in _OPERATIONAL_RW_TABLES:
        op.execute(f"REVOKE ALL ON TABLE {table} FROM api_worker")
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON TABLE {table} TO api_worker")

    # Re-grant on every existing sequence — 0008 only covered sequences that
    # existed at that revision. New tables since then have their own
    # auto-increment sequences (e.g. ``notifications_id_seq``) that
    # ``api_worker`` couldn't use without USAGE.
    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO api_worker")

    # Re-assert ALTER DEFAULT PRIVILEGES so any future table created by the
    # migration role auto-inherits the right grants. ``init_roles.sql`` does
    # this on first postgres boot, but reused volumes may have skipped it.
    op.execute(
        """
        ALTER DEFAULT PRIVILEGES IN SCHEMA public
            GRANT SELECT, INSERT, UPDATE ON TABLES TO api_worker
        """
    )
    op.execute(
        """
        ALTER DEFAULT PRIVILEGES IN SCHEMA public
            GRANT USAGE, SELECT ON SEQUENCES TO api_worker
        """
    )

    # #257 data fix: lowercase any user.status rows that were manually
    # uppercased to work around the SAEnum bug. After the SAEnum config
    # gets ``values_callable`` (separate commit), the canonical persisted
    # form is the lowercase enum value.
    op.execute(
        """
        UPDATE users
           SET status = LOWER(status)
         WHERE status IN ('ACTIVE', 'INACTIVE', 'SUSPENDED')
        """
    )


def downgrade() -> None:
    for table in _OPERATIONAL_RW_TABLES:
        op.execute(f"REVOKE ALL ON TABLE {table} FROM api_worker")
    # The sequence grant and ALTER DEFAULT PRIVILEGES are cumulative — we
    # do not REVOKE them here because 0008's analogous grants would also
    # need to come back, and stacking partial revokes risks leaving the
    # role in a half-functional state. Treat this migration as
    # forward-only for the privilege baseline.
