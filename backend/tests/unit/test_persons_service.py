"""Unit tests for the person identity-resolution service (issue #91).

Uses an in-memory SQLite session because the service only relies on basic
CRUD + JSON columns, both of which SQLAlchemy emulates fine on SQLite. End-to-end
behaviour against real Postgres lives in the existing ETL integration tests
(``backend/tests/integration/...``) since the service shares utilities with the
ETL pipeline.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import Inquiry, Person, Search
from src.persons.service import (
    compute_dedup_key,
    get_persons_by_search,
    list_persons_for_search_results,
    merge_existing_person,
    process_person,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=True, future=True)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def search(db: Session) -> Search:
    inquiry = Inquiry(code="INQ-1", status="open")
    db.add(inquiry)
    db.flush()
    s = Search(inquiry_id=inquiry.id, query="test", status="running")
    db.add(s)
    db.flush()
    return s


class TestComputeDedupKey:
    def test_cpf_takes_precedence(self):
        key = compute_dedup_key({"cpf": "123.456.789-09", "full_name": "Joao Silva"})
        assert key == "cpf:12345678909"

    def test_cnpj_used_when_no_cpf(self):
        key = compute_dedup_key({"cnpj": "12.345.678/0001-95"})
        assert key == "cnpj:12345678000195"

    def test_primary_email_falls_back_after_documents(self):
        key = compute_dedup_key({"primary_email": "Joao@EXAMPLE.com"})
        assert key == "email:joao@example.com"

    def test_plain_email_field_also_works(self):
        key = compute_dedup_key({"email": "  joao@example.com  "})
        assert key == "email:joao@example.com"

    def test_name_used_when_no_unique_documents(self):
        key = compute_dedup_key({"full_name": "João DA Silva"})
        assert key == "name:joao da silva"

    def test_deterministic(self):
        a = compute_dedup_key({"cpf": "12345678909", "full_name": "X"})
        b = compute_dedup_key({"cpf": "12345678909", "full_name": "X"})
        assert a == b

    def test_invalid_cpf_falls_through(self):
        # 5 digits is not a valid CPF; the function should fall through.
        key = compute_dedup_key({"cpf": "12345", "full_name": "Joao"})
        assert key == "name:joao"

    def test_empty_identifiers_fallback_to_sha256(self):
        # Pathological case — the function is total, never returns "".
        key = compute_dedup_key({"random_field": "value"})
        assert key.startswith("sha256:")
        assert len(key) > len("sha256:")


class TestProcessPerson:
    def test_inserts_when_absent(self, db: Session, search: Search):
        person = process_person(
            db,
            search.id,
            {
                "full_name": "Maria Souza",
                "phones": ["+5561987654321"],
                "emails": ["maria@example.com"],
            },
            source="dodf",
        )

        assert person.id is not None
        assert person.search_id == search.id
        assert person.full_name_normalized == "Maria Souza"
        assert person.name_dedup_key == "email:maria@example.com"  # email wins over name
        assert person.phones == ["+5561987654321"]
        assert person.emails == ["maria@example.com"]
        assert float(person.confidence_score) > 0  # source weight × completeness > 0

    def test_populates_structured_name_columns(self, db: Session, search: Search):
        """The persons service decomposes the full name into structured
        components on every INSERT — issue #55. Empty components persist
        as NULL via :meth:`NameComponents.to_dict`."""
        person = process_person(
            db,
            search.id,
            {"full_name": "Dr. João Pedro da Silva Filho"},
            source="dodf",
        )
        assert person.first_name == "João"
        assert person.middle_names == "Pedro"
        assert person.surname == "da Silva"
        assert person.suffix == "Filho"

    def test_single_name_leaves_optional_columns_null(self, db: Session, search: Search):
        person = process_person(
            db,
            search.id,
            {"full_name": "Ana"},
            source="dodf",
        )
        assert person.first_name == "Ana"
        assert person.middle_names is None
        assert person.surname is None
        assert person.suffix is None

    def test_truncates_overlong_name_to_column_limits(self, db: Session, search: Search):
        """NER can surface a URL as a "name" (e.g. a DODF link with a long slug).
        Inserting it verbatim raised StringDataRightTruncation on Postgres and the
        etl.load task retried forever, hanging the search. process_person must clip
        every name field to its column width so a noisy name never stalls the load."""
        long_url = "https://www.dodf.df.gov.br/dodf/materia/visualizar?co_data=605921&p=" + ("extrato-" * 30)
        assert len(long_url) > 128

        person = process_person(db, search.id, {"full_name": long_url}, source="dodf")

        assert person.id is not None
        assert len(person.full_name_normalized) <= 255
        assert person.first_name is not None and len(person.first_name) <= 128
        assert person.surname is None or len(person.surname) <= 128
        assert len(person.name_dedup_key) <= 255

    def test_merges_when_same_dedup_key_within_search(self, db: Session, search: Search):
        first = process_person(
            db,
            search.id,
            {"full_name": "Maria", "cpf": "12345678909", "phones": ["+5561987654321"]},
            source="dodf",
        )
        second = process_person(
            db,
            search.id,
            {"full_name": "Maria", "cpf": "12345678909", "phones": ["+5561912345678"]},
            source="jusbrasil",
        )

        assert first.id == second.id, "same dedup key should hit the existing row"
        assert sorted(second.phones) == sorted(["+5561987654321", "+5561912345678"])
        assert db.query(Person).filter(Person.search_id == search.id).count() == 1


class TestMergeExistingPerson:
    def _make_person(self, db: Session, search: Search, **overrides) -> Person:
        defaults = {
            "search_id": search.id,
            "full_name_normalized": "Joao Silva",
            "name_dedup_key": "name:joao silva",
            "names_aliases": ["Joao Silva"],
            "phones": ["+5561987654321", "+5561988888888"],
            "emails": ["joao@example.com"],
            "addresses": ["Rua A, 100"],
            "extras": {"_sources": ["dodf"], "obs": "kept"},
            "confidence_score": 0.5,
        }
        defaults.update(overrides)
        person = Person(**defaults)
        db.add(person)
        db.flush()
        return person

    def test_phones_union_does_not_overwrite(self, db: Session, search: Search):
        person = self._make_person(db, search)
        merge_existing_person(
            db,
            person,
            {"full_name": "Joao Silva", "phones": ["+5561977777777"]},
            source="dodf",
        )

        assert sorted(person.phones) == sorted(["+5561987654321", "+5561988888888", "+5561977777777"])

    def test_no_duplicates_within_arrays(self, db: Session, search: Search):
        person = self._make_person(db, search)
        merge_existing_person(
            db,
            person,
            {"full_name": "Joao Silva", "emails": ["joao@example.com", "joao@example.com"]},
            source="dodf",
        )

        assert person.emails == ["joao@example.com"]

    def test_extras_preserved_with_merge_not_replacement(self, db: Session, search: Search):
        person = self._make_person(db, search)
        merge_existing_person(
            db,
            person,
            {"full_name": "Joao Silva", "extras": {"new_key": "new_value"}},
            source="dodf",
        )

        assert person.extras["obs"] == "kept"
        assert person.extras["new_key"] == "new_value"

    def test_confidence_bumps_only_for_new_source(self, db: Session, search: Search):
        person = self._make_person(db, search, confidence_score=0.5, extras={"_sources": ["dodf"]})

        merge_existing_person(
            db,
            person,
            {"full_name": "Joao Silva", "phones": ["+5561977777777"]},
            source="dodf",
        )
        no_bump = float(person.confidence_score)

        merge_existing_person(
            db,
            person,
            {"full_name": "Joao Silva", "phones": ["+5561966666666"]},
            source="jusbrasil",
        )
        bumped = float(person.confidence_score)

        assert bumped >= no_bump + 0.04, "new source should bump score by ~0.05"
        assert bumped <= 1.0, "score is clamped at 1.0"
        assert "jusbrasil" in person.extras["_sources"]
        assert "dodf" in person.extras["_sources"]

    def test_confidence_capped_at_one(self, db: Session, search: Search):
        person = self._make_person(db, search, confidence_score=0.99, extras={"_sources": ["dodf"]})

        merge_existing_person(
            db,
            person,
            {"full_name": "Joao Silva", "phones": ["+5561977777777"]},
            source="jusbrasil",
        )

        assert float(person.confidence_score) <= 1.0


class TestPreComputedConfidence:
    """Honour an existing ``confidence_score`` in the input dict (#124).

    The ETL pipeline runs ``transform_confidence`` before ``load`` and the
    resulting score should not be silently overwritten when ``process_person``
    persists the row.
    """

    def test_process_person_keeps_pre_computed_score_on_insert(self, db: Session, search: Search):
        person = process_person(
            db,
            search.id,
            {
                "full_name": "Alice",
                "cpf": "12345678909",
                "confidence_score": 0.875,  # already computed by the pipeline
            },
            source="dodf",
        )
        # Stored within Numeric(4,3) precision; compare as float.
        assert float(person.confidence_score) == pytest.approx(0.875, abs=0.001)

    def test_process_person_recomputes_when_absent(self, db: Session, search: Search):
        # No confidence_score in the dict -> service computes from source weight
        # × completeness, same as before this PR.
        person = process_person(
            db,
            search.id,
            {"full_name": "Bob", "cpf": "11122233344"},
            source="dodf",
        )
        # ``compute_confidence`` returns > 0 for any filled field; pin the
        # behaviour without re-deriving the magic number here.
        assert float(person.confidence_score) > 0

    def test_merge_uses_candidate_pre_computed_score(self, db: Session, search: Search):
        # First insert with score 0.5
        process_person(
            db,
            search.id,
            {"full_name": "Carol", "cpf": "22233344455", "confidence_score": 0.5},
            source="dodf",
        )
        # Second hit on the SAME source (no +0.05 bump) with a higher
        # pre-computed score → max(0.5, 0.7) = 0.7
        merged = process_person(
            db,
            search.id,
            {"full_name": "Carol", "cpf": "22233344455", "confidence_score": 0.7},
            source="dodf",
        )
        assert float(merged.confidence_score) == pytest.approx(0.7, abs=0.001)


class TestGetPersonsBySearch:
    def test_returns_only_matching_search(self, db: Session, search: Search):
        process_person(db, search.id, {"full_name": "A", "cpf": "11111111111"}, source="dodf")
        process_person(db, search.id, {"full_name": "B", "cpf": "22222222222"}, source="dodf")

        # Different search → must NOT show up.
        other = Search(inquiry_id=search.inquiry_id, query="other", status="running")
        db.add(other)
        db.flush()
        process_person(db, other.id, {"full_name": "C", "cpf": "33333333333"}, source="dodf")

        rows = get_persons_by_search(db, search.id)
        assert len(rows) == 2
        assert {r.full_name_normalized for r in rows} == {"A", "B"}


class TestListPersonsForSearchResults:
    """Issue #221 — ``sources`` is surfaced from ``extras['_sources']``.

    The list-API helper feeds both ``GET /api/searches/{id}/results`` (#56)
    and ``GET /api/dossiers/{id}`` (#220), so the wire shape needs to stay
    in sync across both surfaces. The contract: ``sources`` is always a
    list (never missing / null), values are scraper *names*, and the
    list is empty when the row never accumulated any source attribution.
    """

    def test_sources_populated_when_extras_has_sources(self, db: Session, search: Search):
        process_person(db, search.id, {"full_name": "Alice", "cpf": "11111111111"}, source="dodf")
        process_person(db, search.id, {"full_name": "Alice", "cpf": "11111111111"}, source="jusbrasil")

        items = list_persons_for_search_results(db, search.id)
        assert len(items) == 1
        assert items[0]["sources"] == ["dodf", "jusbrasil"]

    def test_sources_empty_list_when_no_sources_attribute(self, db: Session, search: Search):
        # Hand-crafted row without an ``extras`` payload — represents a row
        # written by older paths or a hypothetical migration. The API
        # contract is "always a list", so default to ``[]`` rather than
        # ``None`` / missing key.
        person = Person(
            search_id=search.id,
            full_name_normalized="Bob",
            name_dedup_key="name:bob",
            confidence_score=0.5,
        )
        db.add(person)
        db.flush()

        items = list_persons_for_search_results(db, search.id)
        assert len(items) == 1
        assert items[0]["sources"] == []

    def test_sources_filter_drops_falsy_entries(self, db: Session, search: Search):
        # Defensive: a malformed extras row with an empty / None entry
        # must not leak into the API. Names get coerced to ``str`` in case
        # a non-string value sneaks in via legacy data.
        person = Person(
            search_id=search.id,
            full_name_normalized="Carol",
            name_dedup_key="name:carol",
            confidence_score=0.5,
            extras={"_sources": ["dodf", "", None, "receita"]},
        )
        db.add(person)
        db.flush()

        items = list_persons_for_search_results(db, search.id)
        assert items[0]["sources"] == ["dodf", "receita"]
