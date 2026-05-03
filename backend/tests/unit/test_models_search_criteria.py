"""Unit tests for the #106 search_criteria table.

Validates the SQLAlchemy model declaration for ``search_criteria``
(CRITERIO_BUSCA in the modelling document) and the back-reference on
``Search.criteria`` that downstream services (#72) rely on.
"""

from __future__ import annotations

import pytest
from sqlalchemy import DateTime, ForeignKey, String, Text

from database.models import Search, SearchCriterion


@pytest.mark.unit
class TestSearchCriterion:
    def test_table_name(self):
        assert SearchCriterion.__tablename__ == "search_criteria"

    def test_search_id_is_required_indexed_fk(self):
        col = SearchCriterion.__table__.columns["search_id"]
        assert col.nullable is False
        assert col.index is True
        assert any(isinstance(c, ForeignKey) and c.column.table.name == "searches" for c in col.foreign_keys)

    def test_criterion_type_is_required_string_32(self):
        col = SearchCriterion.__table__.columns["criterion_type"]
        assert col.nullable is False
        assert isinstance(col.type, String)
        assert col.type.length == 32

    def test_criterion_value_is_required_text(self):
        col = SearchCriterion.__table__.columns["criterion_value"]
        assert col.nullable is False
        assert isinstance(col.type, Text)

    def test_created_at_is_required_datetime(self):
        col = SearchCriterion.__table__.columns["created_at"]
        assert col.nullable is False
        assert isinstance(col.type, DateTime)

    def test_search_back_ref_exists(self):
        """Downstream services (#72) iterate ``search.criteria`` — pin the relationship."""
        assert "criteria" in Search.__mapper__.relationships
        rel = Search.__mapper__.relationships["criteria"]
        assert rel.mapper.class_ is SearchCriterion
