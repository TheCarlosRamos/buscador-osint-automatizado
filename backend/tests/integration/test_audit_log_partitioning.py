"""Integration test: audit_logs is monthly RANGE-partitioned on created_at.

Validates the partitioning added by migration 0006_partition_audit_logs:

- ``audit_logs`` is the partitioned parent (no rows physically stored on it).
- Inserts route to the correct ``audit_logs_p_YYYY_MM`` child partition.
- ``ensure_audit_log_partition(target_month)`` is idempotent and creates the
  expected child partition for an arbitrary future month.

Skips when Postgres env vars aren't set.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, text


def _database_url() -> str | None:
    user = os.getenv("POSTGRES_USER")
    password = os.getenv("POSTGRES_PASSWORD")
    host = os.getenv("POSTGRES_HOST")
    db = os.getenv("POSTGRES_DB")
    port = os.getenv("POSTGRES_PORT", "5432")
    if not all([user, password, host, db]):
        return None
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}"


@pytest.fixture
def engine():
    url = _database_url()
    if not url:
        pytest.skip("Postgres env vars not set")
    eng = create_engine(url)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"Postgres not reachable: {exc}")
    yield eng
    eng.dispose()


@pytest.mark.integration
class TestAuditLogPartitioning:
    def test_audit_logs_is_partitioned_parent(self, engine):
        with engine.connect() as conn:
            relkind = conn.execute(text("SELECT relkind FROM pg_class WHERE relname = 'audit_logs'")).scalar_one()
        assert relkind == "p", f"audit_logs should be a partitioned table, got relkind={relkind!r}"

    def test_initial_partitions_exist(self, engine):
        """The migration creates partitions for prev/current/+1/+2 months."""
        with engine.connect() as conn:
            partitions = {
                row[0]
                for row in conn.execute(
                    text(
                        """
                        SELECT inhrelid::regclass::text
                        FROM pg_inherits
                        WHERE inhparent = 'audit_logs'::regclass
                        """
                    )
                )
            }
        # At least four monthly partitions must exist immediately after migration.
        assert len(partitions) >= 4, partitions
        for name in partitions:
            assert name.startswith("audit_logs_p_"), name

    def test_insert_routes_to_current_month_partition(self, engine):
        now = datetime.now(UTC)
        expected_partition = f"audit_logs_p_{now.strftime('%Y_%m')}"

        with engine.begin() as conn:
            row_id = conn.execute(
                text(
                    """
                    INSERT INTO audit_logs (actor, action, payload, created_at)
                    VALUES ('test:partitioning', 'test.current_month', '{}', :ts)
                    RETURNING id
                    """
                ),
                {"ts": now},
            ).scalar_one()

            actual = conn.execute(
                # expected_partition is built from strftime output — no user input.
                text(f"SELECT count(*) FROM {expected_partition} WHERE id = :id"),  # noqa: S608
                {"id": row_id},
            ).scalar_one()
            assert actual == 1, f"row {row_id} did not land in {expected_partition}"

            # Cleanup via bypass.
            conn.execute(text("SET LOCAL audit_log.allow_writes = 'on'"))
            conn.execute(text("DELETE FROM audit_logs WHERE id = :id"), {"id": row_id})

    def test_ensure_audit_log_partition_is_idempotent(self, engine):
        # Send a full timestamptz (not a date) so the helper receives the same
        # type as the partition-key column and is not subject to a session-tz
        # implicit cast at partition-creation time.
        future_month = (datetime.now(UTC) + timedelta(days=180)).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        partition_name = f"audit_logs_p_{future_month.strftime('%Y_%m')}"

        with engine.begin() as conn:
            conn.execute(text("SELECT ensure_audit_log_partition(:m)"), {"m": future_month})
            conn.execute(text("SELECT ensure_audit_log_partition(:m)"), {"m": future_month})  # second call: no-op

            exists = conn.execute(text("SELECT 1 FROM pg_class WHERE relname = :n"), {"n": partition_name}).scalar()
            assert exists == 1
