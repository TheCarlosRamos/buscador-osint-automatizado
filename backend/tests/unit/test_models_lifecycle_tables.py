"""Unit tests for the #26-D lifecycle tables.

Validates the SQLAlchemy model declarations for:

- ``temporary_collection_results`` (RESULTADO_COLETA_TEMPORARIA)
- ``data_exports`` (EXPORTACAO_DADOS)

Both are pruning targets for #79; the test pins the columns that #79 will
filter on (``expires_at``, ``generated_at``) so a future schema rename
breaks the test instead of silently breaking pruning.
"""

from __future__ import annotations

import pytest
from sqlalchemy import DateTime, ForeignKey, Integer

from database.models import DataExport, TemporaryCollectionResult


@pytest.mark.unit
class TestTemporaryCollectionResult:
    def test_table_name(self):
        assert TemporaryCollectionResult.__tablename__ == "temporary_collection_results"

    def test_pruning_key_is_indexed_not_null_datetime(self):
        col = TemporaryCollectionResult.__table__.columns["expires_at"]
        assert col.nullable is False
        assert isinstance(col.type, DateTime)
        assert col.index is True

    def test_search_id_is_required_fk(self):
        col = TemporaryCollectionResult.__table__.columns["search_id"]
        assert col.nullable is False
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "searches" for c in col.foreign_keys)

    def test_source_id_is_nullable_fk_to_sources(self):
        """FK to sources.id wired in by #90/#105 — replaced the deferred TODO."""
        col = TemporaryCollectionResult.__table__.columns["source_id"]
        assert col.nullable is True
        assert isinstance(col.type, Integer)
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "sources" for c in col.foreign_keys)


@pytest.mark.unit
class TestDataExport:
    def test_table_name(self):
        assert DataExport.__tablename__ == "data_exports"

    def test_pruning_key_is_indexed_not_null_datetime(self):
        col = DataExport.__table__.columns["generated_at"]
        assert col.nullable is False
        assert isinstance(col.type, DateTime)
        assert col.index is True

    def test_requested_by_is_required_fk_to_users(self):
        col = DataExport.__table__.columns["requested_by"]
        assert col.nullable is False
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "users" for c in col.foreign_keys)

    def test_subject_id_is_nullable_fk_to_persons(self):
        col = DataExport.__table__.columns["subject_id"]
        assert col.nullable is True
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "persons" for c in col.foreign_keys)
