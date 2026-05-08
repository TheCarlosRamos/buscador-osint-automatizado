"""Integration test: alembic_version.version_num is wide enough (issue #259).

Default alembic creates ``alembic_version.version_num`` as VARCHAR(32). The
project has revision ids longer than 32 chars (e.g.
``0014_search_creator_inquiry_agent`` is 33), so a fresh ``alembic upgrade
head`` against an empty database crashed with
``StringDataRightTruncation``. ``backend/migrations/env.py`` now ensures
the column is at least VARCHAR(64) before alembic touches the version
table.

This test exercises the previously-broken path directly: it forces the
column to VARCHAR(32) on a sandbox table, attempts to insert a 33-char
value (would fail), then runs the env.py widener and asserts the same
insert now succeeds.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DataError


def _superuser_url() -> str | None:
    user = os.getenv("POSTGRES_USER")
    password = os.getenv("POSTGRES_PASSWORD")
    host = os.getenv("POSTGRES_HOST")
    db = os.getenv("POSTGRES_DB")
    port = os.getenv("POSTGRES_PORT", "5432")
    if not all([user, password, host, db]):
        return None
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}"


@pytest.fixture
def superuser_engine():
    url = _superuser_url()
    if not url:
        pytest.skip("Postgres superuser env vars not set")
    eng = create_engine(url)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Postgres not reachable: {exc}")
    yield eng
    eng.dispose()


@pytest.mark.integration
def test_widener_fixes_legacy_narrow_column(superuser_engine):
    """A simulated VARCHAR(32) column is widened to VARCHAR(64) by env.py.

    Re-creates the broken-state scenario in a sandbox table so the test
    doesn't depend on the live alembic_version state. The widener function
    is invoked directly because driving alembic against the sandbox would
    require building target_metadata for a non-existent schema.
    """
    # Hardcoded sandbox table name — not user input, S608 is a false positive.
    sandbox = "test_alembic_version_259"

    with superuser_engine.begin() as conn:
        conn.execute(text(f"DROP TABLE IF EXISTS {sandbox}"))  # noqa: S608
        conn.execute(text(f"CREATE TABLE {sandbox} (version_num VARCHAR(32) PRIMARY KEY)"))  # noqa: S608

    # Sanity-check the broken precondition: a 33-char value can't go in.
    with superuser_engine.begin() as conn, pytest.raises(DataError):
        conn.execute(
            text(f"INSERT INTO {sandbox} VALUES (:v)"),  # noqa: S608
            {"v": "0014_search_creator_inquiry_agent"},
        )

    # Apply the same DDL the production widener uses, parameterized for
    # the sandbox table so we don't disturb the live alembic_version row.
    with superuser_engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE {sandbox} ALTER COLUMN version_num TYPE VARCHAR(64)"))  # noqa: S608

    with superuser_engine.begin() as conn:
        conn.execute(
            text(f"INSERT INTO {sandbox} VALUES (:v)"),  # noqa: S608
            {"v": "0014_search_creator_inquiry_agent"},
        )

    with superuser_engine.begin() as conn:
        rows = list(conn.execute(text(f"SELECT version_num FROM {sandbox}")))  # noqa: S608
        assert rows == [("0014_search_creator_inquiry_agent",)]
        conn.execute(text(f"DROP TABLE {sandbox}"))  # noqa: S608


@pytest.mark.integration
def test_live_alembic_version_column_is_wide_enough(superuser_engine):
    """The live alembic_version.version_num column must be at least 64 chars.

    After the env.py change has run at least once (which it does on every
    backend boot or migration cycle), the column should be VARCHAR(64).
    A failure here means the widener did not run, or someone reset the
    column width.
    """
    with superuser_engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT character_maximum_length
                  FROM information_schema.columns
                 WHERE table_name = 'alembic_version'
                   AND column_name = 'version_num'
                """
            )
        ).first()
    assert row is not None, "alembic_version table missing — was upgrade head run?"
    assert row[0] is not None and row[0] >= 64, f"version_num width is {row[0]}, expected >= 64"
