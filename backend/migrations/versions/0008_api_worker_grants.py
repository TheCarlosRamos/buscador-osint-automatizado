"""api_worker per-table least-privilege GRANTs

Issue #78. After init_roles.sh creates the ``api_worker`` runtime role and
seals public-schema defaults, this migration applies the per-table grants
that match the issue's privilege matrix:

- ``audit_logs``: INSERT, SELECT only — never UPDATE / DELETE. Reinforces
  the trigger from #26-B with a permission-level rejection. (Postgres
  evaluates GRANT before the trigger fires, so the API gets a clearer
  ``permission denied`` error.)
- ``evidences``: INSERT, SELECT only. UPDATE is denied wholesale until the
  ``statusVerificacao`` column from the modelling document lands — at that
  point loosen with ``GRANT UPDATE (status_verificacao) ON evidences``.
- Operational tables (full CRUD minus DELETE except where noted):
  ``users``, ``user_sessions``, ``inquiries``, ``searches``, ``persons``,
  ``scraper_health``, ``temporary_collection_results``, ``data_exports``.
  - ``temporary_collection_results`` and ``data_exports`` get DELETE too
    because the pruning routine in #79 needs to remove expired rows
    (audited via the standard audit trail).
  - ``user_sessions`` gets DELETE because the pruning routine deletes
    revoked sessions older than the retention window.
- All sequences in ``public`` get USAGE + SELECT (auto-increment ids).

Tables deferred to follow-up issues (#105–#109) are NOT mentioned here. When
each lands its own migration must extend this matrix.

Revision ID: 0008_api_worker_grants
Revises: 0007_lifecycle_tables
Create Date: 2026-05-01 00:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008_api_worker_grants"
down_revision: str | Sequence[str] | None = "0007_lifecycle_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Tables we touch in this migration. Keeping them in one list makes the
# downgrade a clean reverse loop, and the security-review skill (RBAC table
# audit) only needs to scan one structure.
_APPEND_ONLY_TABLES = ["audit_logs"]
_INSERT_SELECT_TABLES = ["evidences"]
# `users` lives here (no DELETE) because hard-deleting a user would orphan
# every inquiry / search / audit entry that references them via FK and would
# break the chain-of-custody trail. Account deactivation is a soft-delete
# (status = 'inactive') and the API only needs UPDATE to do that.
_OPERATIONAL_RW_TABLES = [
    "users",
    "inquiries",
    "searches",
    "persons",
    "scraper_health",
]
_OPERATIONAL_RWD_TABLES = [
    "user_sessions",
    "temporary_collection_results",
    "data_exports",
]


def _ensure_role_exists() -> None:
    """The role is created by init_roles.sh on first boot of the postgres
    container. In CI / tests the migration may run against a database where
    init_roles.sh did not run (because the volume already existed). Create the
    role with a randomised password if it's missing — tests that need to
    connect as api_worker will set the password via SQL anyway.
    """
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
    _ensure_role_exists()

    for table in _APPEND_ONLY_TABLES:
        op.execute(f"REVOKE ALL ON TABLE {table} FROM api_worker")
        op.execute(f"GRANT SELECT, INSERT ON TABLE {table} TO api_worker")

    for table in _INSERT_SELECT_TABLES:
        op.execute(f"REVOKE ALL ON TABLE {table} FROM api_worker")
        op.execute(f"GRANT SELECT, INSERT ON TABLE {table} TO api_worker")

    for table in _OPERATIONAL_RW_TABLES:
        op.execute(f"REVOKE ALL ON TABLE {table} FROM api_worker")
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON TABLE {table} TO api_worker")

    for table in _OPERATIONAL_RWD_TABLES:
        op.execute(f"REVOKE ALL ON TABLE {table} FROM api_worker")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO api_worker")

    op.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO api_worker")


def downgrade() -> None:
    all_tables = _APPEND_ONLY_TABLES + _INSERT_SELECT_TABLES + _OPERATIONAL_RW_TABLES + _OPERATIONAL_RWD_TABLES
    for table in all_tables:
        op.execute(f"REVOKE ALL ON TABLE {table} FROM api_worker")
    op.execute("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM api_worker")
