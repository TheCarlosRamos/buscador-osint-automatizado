"""Unit tests for the #108 dossiers table.

Validates the SQLAlchemy model declaration for ``dossiers`` (DOSSIE in the
modelling document). Pins the 1:1 relationship with ``searches`` via
``search_id`` UNIQUE so that breaking it surfaces a test failure instead
of silently allowing duplicate dossiers per search (#74).
"""

from __future__ import annotations

import pytest
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text

from database.models import Dossier


@pytest.mark.unit
class TestDossier:
    def test_table_name(self):
        assert Dossier.__tablename__ == "dossiers"

    def test_search_id_is_required_unique_fk(self):
        """1:1 with searches per #74 — UNIQUE pins the cardinality."""
        col = Dossier.__table__.columns["search_id"]
        assert col.nullable is False
        assert col.unique is True
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "searches" for c in col.foreign_keys)

    def test_generated_by_is_required_indexed_fk_to_users(self):
        col = Dossier.__table__.columns["generated_by"]
        assert col.nullable is False
        assert col.index is True
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "users" for c in col.foreign_keys)

    def test_status_is_required_string_16(self):
        col = Dossier.__table__.columns["status"]
        assert col.nullable is False
        assert isinstance(col.type, String)
        assert col.type.length == 16

    def test_classification_is_required_string_32(self):
        col = Dossier.__table__.columns["classification"]
        assert col.nullable is False
        assert isinstance(col.type, String)
        assert col.type.length == 32

    def test_size_bytes_is_required_int(self):
        col = Dossier.__table__.columns["size_bytes"]
        assert col.nullable is False
        assert isinstance(col.type, Integer)

    def test_tsa_token_is_nullable_text(self):
        """Filled async after the TSA round-trip — initially null."""
        col = Dossier.__table__.columns["tsa_token"]
        assert col.nullable is True
        assert isinstance(col.type, Text)

    def test_storage_path_is_required_text(self):
        col = Dossier.__table__.columns["storage_path"]
        assert col.nullable is False
        assert isinstance(col.type, Text)

    def test_sha256_is_required_string_64(self):
        col = Dossier.__table__.columns["sha256"]
        assert col.nullable is False
        assert isinstance(col.type, String)
        assert col.type.length == 64

    def test_created_at_is_required_datetime(self):
        col = Dossier.__table__.columns["created_at"]
        assert col.nullable is False
        assert isinstance(col.type, DateTime)
