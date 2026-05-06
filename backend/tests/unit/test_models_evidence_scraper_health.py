"""Unit tests for the #26-A schema additions.

Validates the SQLAlchemy model changes that the matching Alembic migration
(``0004_evidence_custody_and_scraper_health``) is expected to apply:

- ``evidences`` gains ``inquiry_id``, ``collected_by``, ``tsa_token``, ``read_only``
- New ``scraper_health`` table

We inspect the metadata in-process rather than running the migration so the test
stays in the unit suite (no Postgres needed).
"""

from __future__ import annotations

import pytest
from sqlalchemy import Boolean, ForeignKey, Integer, String, Text

from database.models import Evidence, ScraperHealth


@pytest.mark.unit
class TestEvidenceCustodyColumns:
    def test_evidence_has_chain_of_custody_columns(self):
        cols = Evidence.__table__.columns

        assert "inquiry_id" in cols
        assert "collected_by" in cols
        assert "tsa_token" in cols
        assert "read_only" in cols

    def test_inquiry_id_is_nullable_int_fk_to_inquiries(self):
        col = Evidence.__table__.columns["inquiry_id"]

        assert col.nullable is True
        assert isinstance(col.type, Integer)
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "inquiries" for c in col.foreign_keys)

    def test_collected_by_is_nullable_int_fk_to_users(self):
        col = Evidence.__table__.columns["collected_by"]

        assert col.nullable is True
        assert isinstance(col.type, Integer)
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "users" for c in col.foreign_keys)

    def test_tsa_token_is_nullable_text(self):
        col = Evidence.__table__.columns["tsa_token"]

        assert col.nullable is True
        assert isinstance(col.type, Text)

    def test_read_only_defaults_to_true_and_is_not_nullable(self):
        col = Evidence.__table__.columns["read_only"]

        assert col.nullable is False
        assert isinstance(col.type, Boolean)
        # Server default is sa.true(); we just assert it's set, not its concrete form.
        assert col.server_default is not None

    def test_verification_status_is_nullable_indexed_string_16(self):
        """Added in #69 PR B; nullable so old rows stay valid."""
        col = Evidence.__table__.columns["verification_status"]
        assert col.nullable is True
        assert col.index is True
        assert isinstance(col.type, String)
        assert col.type.length == 16

    def test_parent_evidence_id_is_nullable_indexed_self_fk(self):
        """Added in #69 PR B; supports the amendment chain (parent → amendment)."""
        col = Evidence.__table__.columns["parent_evidence_id"]
        assert col.nullable is True
        assert col.index is True
        assert isinstance(col.type, Integer)
        # Self-referential FK targeting evidences.id with ON DELETE SET NULL
        # so a purged parent doesn't cascade and orphan the amendment.
        fk = next(iter(col.foreign_keys))
        assert fk.column.table.name == "evidences"
        assert fk.ondelete == "SET NULL"


@pytest.mark.unit
class TestScraperHealthModel:
    def test_table_name(self):
        assert ScraperHealth.__tablename__ == "scraper_health"

    def test_required_columns_present(self):
        cols = ScraperHealth.__table__.columns

        expected = {"id", "scraper_name", "status", "last_check_at", "message", "created_at", "updated_at"}
        assert expected.issubset(set(cols.keys()))

    def test_scraper_name_is_unique(self):
        col = ScraperHealth.__table__.columns["scraper_name"]
        assert col.unique is True
        assert col.nullable is False

    def test_status_defaults_to_active(self):
        col = ScraperHealth.__table__.columns["status"]
        assert col.nullable is False
        assert col.server_default is not None
