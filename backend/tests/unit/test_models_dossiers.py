"""Unit tests for the dossiers table."""

from __future__ import annotations

import pytest
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text

from database.models import Dossier


@pytest.mark.unit
class TestDossier:
    def test_table_name(self):
        assert Dossier.__tablename__ == "dossiers"

    def test_search_id_is_required_fk_but_not_globally_unique(self):
        col = Dossier.__table__.columns["search_id"]
        assert col.nullable is False
        assert col.unique is None
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "searches" for c in col.foreign_keys)

    def test_parent_dossier_id_is_nullable_self_fk(self):
        col = Dossier.__table__.columns["parent_dossier_id"]
        assert col.nullable is True
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "dossiers" for c in col.foreign_keys)

    def test_generated_by_is_required_indexed_fk_to_users(self):
        col = Dossier.__table__.columns["generated_by"]
        assert col.nullable is False
        assert col.index is True
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "users" for c in col.foreign_keys)

    def test_status_is_required_string_24(self):
        col = Dossier.__table__.columns["status"]
        assert col.nullable is False
        assert isinstance(col.type, String)
        assert col.type.length == 24

    def test_classification_is_required_string_32(self):
        col = Dossier.__table__.columns["classification"]
        assert col.nullable is False
        assert isinstance(col.type, String)
        assert col.type.length == 32

    def test_is_latest_version_is_required_boolean(self):
        col = Dossier.__table__.columns["is_latest_version"]
        assert col.nullable is False
        assert isinstance(col.type, Boolean)

    def test_version_number_is_required_int(self):
        col = Dossier.__table__.columns["version_number"]
        assert col.nullable is False
        assert isinstance(col.type, Integer)

    def test_revision_metadata_is_required_json(self):
        col = Dossier.__table__.columns["revision_metadata"]
        assert col.nullable is False
        assert isinstance(col.type, JSON)

    def test_size_bytes_is_required_int(self):
        col = Dossier.__table__.columns["size_bytes"]
        assert col.nullable is False
        assert isinstance(col.type, Integer)

    def test_tsa_token_is_nullable_text(self):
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

    def test_declares_unique_partial_index_for_latest_version(self):
        index = next(idx for idx in Dossier.__table__.indexes if idx.name == "uq_dossiers_latest_per_search")
        assert index.unique is True
