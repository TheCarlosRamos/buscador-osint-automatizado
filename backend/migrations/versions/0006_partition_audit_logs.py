"""monthly partitioning on audit_logs

Issue #26 (sub-task #26-C). Converts ``audit_logs`` to a RANGE-partitioned
table keyed on ``created_at`` with monthly partitions. Required by RNF04 to
keep individual partition sizes manageable as the audit trail grows over
the multi-year retention horizon mandated by the chain-of-custody rules.

What this migration does:

1. Disables the append-only trigger from #26-B for the migration session via
   ``SET LOCAL audit_log.allow_writes = 'on'`` so we can move rows.
2. Renames the current ``audit_logs`` to ``audit_logs_legacy``.
3. Creates a new partitioned ``audit_logs`` (parent) with the same columns.
   Primary key becomes ``(id, created_at)`` because Postgres requires the
   partition key to be part of every unique constraint on a partitioned
   table; the id sequence still guarantees globally-unique ids.
4. Creates initial partitions for the previous month, current month, and
   next two months so existing rows have a home and new rows continue to
   be writable for ~60 days without operator intervention.
5. Creates a SQL helper ``ensure_audit_log_partition(target_month timestamptz)``
   that ops/cron/Celery can call to create the next month's partition
   ahead of time. Idempotent — safe to run repeatedly. The argument and
   internal boundary variables are ``timestamptz`` (matching the
   partition-key column type) so the boundaries are not silently re-cast
   in the local session timezone — this avoids a partition-constraint
   violation when the worker and the API run in different timezones.
6. Copies rows from ``audit_logs_legacy`` into the new partitioned table.
   If a legacy row falls outside the initial partition range it is
   placed using ``ensure_audit_log_partition`` to add the missing month
   first.
7. Drops ``audit_logs_legacy`` and re-creates the append-only trigger from
   #26-B on the new parent table.

The trigger function from #26-B is reused as-is — only the trigger
attachment is recreated.

Revision ID: 0006_partition_audit_logs
Revises: 0005_audit_log_immutable
Create Date: 2026-05-01 00:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_partition_audit_logs"
down_revision: str | Sequence[str] | None = "0005_audit_log_immutable"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_HELPER_FN = """
CREATE OR REPLACE FUNCTION ensure_audit_log_partition(target_month timestamptz)
RETURNS void
LANGUAGE plpgsql
AS $$
DECLARE
    start_ts timestamptz := date_trunc('month', target_month);
    end_ts timestamptz := date_trunc('month', target_month) + interval '1 month';
    partition_name text := format('audit_logs_p_%s', to_char(start_ts AT TIME ZONE 'UTC', 'YYYY_MM'));
BEGIN
    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS %I PARTITION OF audit_logs FOR VALUES FROM (%L) TO (%L)',
        partition_name, start_ts, end_ts
    );
END;
$$;
"""

_RECREATE_TRIGGER = """
CREATE TRIGGER audit_logs_block_update
BEFORE UPDATE ON audit_logs
FOR EACH ROW
EXECUTE FUNCTION audit_logs_block_mutations();

CREATE TRIGGER audit_logs_block_delete
BEFORE DELETE ON audit_logs
FOR EACH ROW
EXECUTE FUNCTION audit_logs_block_mutations();
"""


def upgrade() -> None:
    op.execute("SET LOCAL audit_log.allow_writes = 'on'")
    op.execute("ALTER INDEX ix_audit_logs_action RENAME TO ix_audit_logs_action_legacy")
    op.execute("ALTER INDEX ix_audit_logs_search_id RENAME TO ix_audit_logs_search_id_legacy")
    op.execute("ALTER TABLE audit_logs RENAME TO audit_logs_legacy")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_block_update ON audit_logs_legacy")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_block_delete ON audit_logs_legacy")

    op.execute(
        """
        CREATE TABLE audit_logs (
            id SERIAL,
            search_id INTEGER REFERENCES searches(id),
            actor VARCHAR(128) NOT NULL DEFAULT 'system',
            action VARCHAR(64) NOT NULL,
            entity_type VARCHAR(64),
            entity_id VARCHAR(64),
            payload JSON NOT NULL DEFAULT '{}',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (id, created_at)
        ) PARTITION BY RANGE (created_at)
        """
    )
    op.execute("CREATE INDEX ix_audit_logs_action ON audit_logs (action)")
    op.execute("CREATE INDEX ix_audit_logs_search_id ON audit_logs (search_id)")

    op.execute(_HELPER_FN)
    op.execute(
        """
        DO $$
        DECLARE
            base timestamptz := date_trunc('month', now());
        BEGIN
            PERFORM ensure_audit_log_partition(base - interval '1 month');
            PERFORM ensure_audit_log_partition(base);
            PERFORM ensure_audit_log_partition(base + interval '1 month');
            PERFORM ensure_audit_log_partition(base + interval '2 months');
        END $$;
        """
    )

    op.execute(
        """
        DO $$
        DECLARE
            r record;
        BEGIN
            FOR r IN
                SELECT DISTINCT date_trunc('month', created_at) AS month
                FROM audit_logs_legacy
            LOOP
                PERFORM ensure_audit_log_partition(r.month);
            END LOOP;
        END $$;
        """
    )

    op.execute(
        """
        INSERT INTO audit_logs (
            id, search_id, actor, action, entity_type, entity_id, payload, created_at
        )
        SELECT
            id, search_id, actor, action, entity_type, entity_id, payload, created_at
        FROM audit_logs_legacy
        """
    )

    op.execute(
        """
        SELECT setval(
            pg_get_serial_sequence('audit_logs', 'id'),
            COALESCE((SELECT MAX(id) FROM audit_logs), 1),
            true
        )
        """
    )

    op.execute("DROP TABLE audit_logs_legacy")
    op.execute(_RECREATE_TRIGGER)


def downgrade() -> None:
    op.execute("SET LOCAL audit_log.allow_writes = 'on'")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_block_update ON audit_logs")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_block_delete ON audit_logs")
    op.execute("ALTER INDEX ix_audit_logs_action RENAME TO ix_audit_logs_action_part")
    op.execute("ALTER INDEX ix_audit_logs_search_id RENAME TO ix_audit_logs_search_id_part")
    op.execute("ALTER TABLE audit_logs RENAME TO audit_logs_partitioned")

    op.execute(
        """
        CREATE TABLE audit_logs (
            id SERIAL PRIMARY KEY,
            search_id INTEGER REFERENCES searches(id),
            actor VARCHAR(128) NOT NULL DEFAULT 'system',
            action VARCHAR(64) NOT NULL,
            entity_type VARCHAR(64),
            entity_id VARCHAR(64),
            payload JSON NOT NULL DEFAULT '{}',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX ix_audit_logs_action ON audit_logs (action)")
    op.execute("CREATE INDEX ix_audit_logs_search_id ON audit_logs (search_id)")

    op.execute(
        """
        INSERT INTO audit_logs (
            id, search_id, actor, action, entity_type, entity_id, payload, created_at
        )
        SELECT
            id, search_id, actor, action, entity_type, entity_id, payload, created_at
        FROM audit_logs_partitioned
        """
    )
    op.execute(
        """
        SELECT setval(
            pg_get_serial_sequence('audit_logs', 'id'),
            COALESCE((SELECT MAX(id) FROM audit_logs), 1),
            true
        )
        """
    )

    op.execute("DROP TABLE audit_logs_partitioned")
    op.execute("DROP FUNCTION IF EXISTS ensure_audit_log_partition(timestamptz)")
    op.execute(_RECREATE_TRIGGER)
