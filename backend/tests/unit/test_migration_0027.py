"""Unit test for migration ``0027_evidence_persons_join`` (#232).

Validates the forward + reverse paths of the migration in isolation
against a fresh SQLite engine. The full alembic chain isn't tested
because earlier migrations use Postgres-specific features (JSONB
columns, partition triggers, GRANTs) that don't translate to SQLite —
that's expected and documented in the migration files themselves.

What this test catches:

1. Migration's ``upgrade()`` body runs without syntax errors against a
   fresh DB. A migration that drifts from the SQLAlchemy DDL idiom
   (e.g. mistyped column name, wrong FK syntax) fails here.
2. The resulting schema contains the expected table + indexes + FKs.
3. ``downgrade()`` is the inverse — runs without errors and drops the
   table cleanly.

The model-based ``Base.metadata.create_all`` path is the source of
truth in unit tests (the ETL fixtures use it). This test asserts the
migration produces the **same** schema shape so a mismatch is caught
before it reaches Postgres.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect

from database.connection import Base
from database.models import Evidence, Person  # noqa: F401 — ensure tables exist on metadata

pytestmark = pytest.mark.unit

_MIGRATION_PATH = Path(__file__).resolve().parents[2] / "migrations" / "versions" / "0027_evidence_persons_join.py"


def _load_migration_module() -> ModuleType:
    """Load the migration file by path — the filename starts with a
    digit so a normal ``import`` won't work. ``importlib`` reads the
    bytes off disk so the test stays decoupled from any sys.path
    sleight-of-hand the alembic CLI does."""
    spec = importlib.util.spec_from_file_location("migration_0027", _MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seed_prereq_tables(engine) -> None:
    """Create only the tables the migration's FK targets.

    ``evidence_persons`` references ``evidences(id)`` and ``persons(id)``.
    The models ship those tables; we use ``create_all`` filtered to the
    two so the test doesn't have to run every prior migration first.
    """
    Base.metadata.create_all(
        engine,
        tables=[
            Base.metadata.tables["searches"],
            Base.metadata.tables["evidences"],
            Base.metadata.tables["persons"],
        ],
    )


def test_upgrade_creates_evidence_persons_table() -> None:
    migration = _load_migration_module()

    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    _seed_prereq_tables(engine)

    with engine.begin() as conn:
        ctx = MigrationContext.configure(connection=conn)
        with Operations.context(ctx):
            migration.upgrade()

    inspector = inspect(engine)
    assert "evidence_persons" in inspector.get_table_names()

    columns = {col["name"]: col for col in inspector.get_columns("evidence_persons")}
    assert set(columns) == {"evidence_id", "person_id", "weight", "created_at"}
    assert columns["evidence_id"]["nullable"] is False
    assert columns["person_id"]["nullable"] is False
    assert columns["weight"]["nullable"] is False

    fks = inspector.get_foreign_keys("evidence_persons")
    fk_targets = {tuple(fk["constrained_columns"]): fk["referred_table"] for fk in fks}
    assert fk_targets[("evidence_id",)] == "evidences"
    assert fk_targets[("person_id",)] == "persons"
    # Both FKs cascade so a delete on the parent row drops the link.
    cascade_options = {tuple(fk["constrained_columns"]): fk["options"].get("ondelete") for fk in fks}
    assert cascade_options[("evidence_id",)] == "CASCADE"
    assert cascade_options[("person_id",)] == "CASCADE"

    pk = inspector.get_pk_constraint("evidence_persons")
    assert set(pk["constrained_columns"]) == {"evidence_id", "person_id"}

    indexes = {idx["name"] for idx in inspector.get_indexes("evidence_persons")}
    assert "ix_evidence_persons_person_id" in indexes


def test_downgrade_drops_evidence_persons_table() -> None:
    migration = _load_migration_module()

    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    _seed_prereq_tables(engine)

    with engine.begin() as conn:
        ctx = MigrationContext.configure(connection=conn)
        with Operations.context(ctx):
            migration.upgrade()
            migration.downgrade()

    inspector = inspect(engine)
    assert "evidence_persons" not in inspector.get_table_names()
