"""Unit tests for the #107 collection_results table.

Validates the SQLAlchemy model declaration for ``collection_results``
(RESULTADO_COLETA in the modelling document) — the durable counterpart of
``temporary_collection_results``. Pins that ``source_id`` deliberately has
no FK constraint until the FONTE table lands (#105).
"""

from __future__ import annotations

import pytest
from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text

from database.models import CollectionResult


@pytest.mark.unit
class TestCollectionResult:
    def test_table_name(self):
        assert CollectionResult.__tablename__ == "collection_results"

    def test_search_id_is_required_indexed_fk(self):
        col = CollectionResult.__table__.columns["search_id"]
        assert col.nullable is False
        assert col.index is True
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "searches" for c in col.foreign_keys)

    def test_source_id_is_nullable_indexed_fk_to_sources(self):
        """FK to sources.id wired in by #90/#105 — replaced the deferred TODO."""
        col = CollectionResult.__table__.columns["source_id"]
        assert col.nullable is True
        assert col.index is True
        assert isinstance(col.type, Integer)
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "sources" for c in col.foreign_keys)

    def test_status_is_required_string_32(self):
        col = CollectionResult.__table__.columns["status"]
        assert col.nullable is False
        assert isinstance(col.type, String)
        assert col.type.length == 32

    def test_raw_data_is_required_json(self):
        col = CollectionResult.__table__.columns["raw_data"]
        assert col.nullable is False
        assert isinstance(col.type, JSON)

    def test_content_hash_is_required_string_64(self):
        col = CollectionResult.__table__.columns["content_hash"]
        assert col.nullable is False
        assert isinstance(col.type, String)
        assert col.type.length == 64

    def test_attempts_is_required_int(self):
        col = CollectionResult.__table__.columns["attempts"]
        assert col.nullable is False
        assert isinstance(col.type, Integer)

    def test_last_error_is_nullable_text(self):
        col = CollectionResult.__table__.columns["last_error"]
        assert col.nullable is True
        assert isinstance(col.type, Text)

    def test_collected_at_is_required_datetime(self):
        col = CollectionResult.__table__.columns["collected_at"]
        assert col.nullable is False
        assert isinstance(col.type, DateTime)

    def test_created_at_is_required_datetime(self):
        col = CollectionResult.__table__.columns["created_at"]
        assert col.nullable is False
        assert isinstance(col.type, DateTime)
