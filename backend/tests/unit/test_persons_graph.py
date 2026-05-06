"""Unit tests for :mod:`src.persons.graph` (issue #54).

Covers the cross-search link-builder + the BFS canonical resolver.
The graph is small (a single inquiry has at most a few dozen
persons), so plain BFS is more than enough — these tests pin both
the matching priority and the transitive resolution.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import AuditLog, Inquiry, Person, PersonLink, Search
from src.persons.graph import (
    build_links_for_search,
    get_canonical_person,
)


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
def inquiry_with_two_searches(db: Session) -> tuple[int, int, int]:
    """Inquiry + two sibling searches. Returns ``(inquiry_id, search_a_id, search_b_id)``."""
    inquiry = Inquiry(code="INQ-G-1")
    db.add(inquiry)
    db.flush()
    search_a = Search(inquiry_id=inquiry.id, query="a")
    search_b = Search(inquiry_id=inquiry.id, query="b")
    db.add_all([search_a, search_b])
    db.flush()
    return inquiry.id, search_a.id, search_b.id


def _make_person(
    db: Session,
    *,
    search_id: int,
    full_name: str = "Pessoa",
    surname: str | None = None,
    first_name: str | None = None,
    cpfs: list[str] | None = None,
    emails: list[str] | None = None,
    phones: list[str] | None = None,
    name_dedup_key: str = "",
) -> Person:
    extras: dict[str, list[str]] = {}
    if cpfs:
        extras["cpfs"] = cpfs
    person = Person(
        search_id=search_id,
        full_name_normalized=full_name,
        name_dedup_key=name_dedup_key or full_name.lower(),
        first_name=first_name,
        surname=surname,
        emails=emails or [],
        phones=phones or [],
        extras=extras,
    )
    db.add(person)
    db.flush()
    return person


@pytest.mark.unit
class TestBuildLinksForSearch:
    def test_cpf_overlap_creates_exact_link(self, db: Session, inquiry_with_two_searches):
        _, sa_id, sb_id = inquiry_with_two_searches
        _make_person(db, search_id=sa_id, full_name="Maria", cpfs=["12345678909"])
        _make_person(db, search_id=sb_id, full_name="Maria S.", cpfs=["12345678909"])

        links = build_links_for_search(db, sb_id)
        assert len(links) == 1

        link = db.query(PersonLink).first()
        assert link is not None
        assert link.algorithm == "cpf_exact"
        assert float(link.similarity_score) == 1.0

    def test_email_overlap_creates_exact_link(self, db: Session, inquiry_with_two_searches):
        _, sa_id, sb_id = inquiry_with_two_searches
        _make_person(db, search_id=sa_id, emails=["alice@example.com"])
        _make_person(db, search_id=sb_id, emails=["alice@example.com"])

        build_links_for_search(db, sb_id)
        link = db.query(PersonLink).first()
        assert link is not None
        assert link.algorithm == "email_exact"

    def test_phone_overlap_creates_exact_link(self, db: Session, inquiry_with_two_searches):
        _, sa_id, sb_id = inquiry_with_two_searches
        _make_person(db, search_id=sa_id, phones=["+5561987654321"])
        _make_person(db, search_id=sb_id, phones=["+5561987654321"])

        build_links_for_search(db, sb_id)
        link = db.query(PersonLink).first()
        assert link is not None
        assert link.algorithm == "phone_exact"

    def test_surname_initial_creates_strong_link(self, db: Session, inquiry_with_two_searches):
        _, sa_id, sb_id = inquiry_with_two_searches
        _make_person(
            db,
            search_id=sa_id,
            full_name="João da Silva",
            first_name="João",
            surname="da Silva",
            name_dedup_key="joao da silva",
        )
        _make_person(
            db,
            search_id=sb_id,
            full_name="J. da Silva",
            first_name="João",
            surname="da Silva",
            name_dedup_key="j da silva",  # close enough but not via token-set
        )

        build_links_for_search(db, sb_id)
        link = db.query(PersonLink).first()
        assert link is not None
        # Identifier rules don't fire (no overlap), so the surname-
        # initial rule wins over token-set ratio.
        assert link.algorithm == "surname_initial"
        assert float(link.similarity_score) == 0.85

    def test_no_match_creates_no_link(self, db: Session, inquiry_with_two_searches):
        _, sa_id, sb_id = inquiry_with_two_searches
        _make_person(db, search_id=sa_id, full_name="João Silva", name_dedup_key="joao silva")
        _make_person(db, search_id=sb_id, full_name="Carlos Mendes", name_dedup_key="carlos mendes")
        # No identifier overlap, different surnames, dedup keys far
        # apart — no rule fires.
        links = build_links_for_search(db, sb_id)
        assert links == []
        assert db.query(PersonLink).count() == 0

    def test_idempotent_rerun_produces_no_duplicate_link(self, db: Session, inquiry_with_two_searches):
        """Re-running the link-builder must NOT create duplicate edges
        — the UNIQUE constraint catches it; the function swallows."""
        _, sa_id, sb_id = inquiry_with_two_searches
        _make_person(db, search_id=sa_id, cpfs=["12345678909"])
        _make_person(db, search_id=sb_id, cpfs=["12345678909"])

        first = build_links_for_search(db, sb_id)
        second = build_links_for_search(db, sb_id)
        assert len(first) == 1
        assert second == []  # rerun returns no new ids
        assert db.query(PersonLink).count() == 1

    def test_audit_log_records_each_link(self, db: Session, inquiry_with_two_searches):
        _, sa_id, sb_id = inquiry_with_two_searches
        _make_person(db, search_id=sa_id, cpfs=["12345678909"])
        _make_person(db, search_id=sb_id, cpfs=["12345678909"])
        build_links_for_search(db, sb_id)

        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "person.link.create")).scalars())
        assert len(rows) == 1
        assert rows[0].entity_type == "person_links"
        assert rows[0].payload["algorithm"] == "cpf_exact"

    def test_no_inquiry_id_short_circuits(self, db: Session):
        """Search without an inquiry_id (legacy data) → degrade to no-op."""
        # Create a search not linked to any inquiry.
        search = Search(query="orphan")
        db.add(search)
        db.flush()
        _make_person(db, search_id=search.id, cpfs=["12345678909"])
        assert build_links_for_search(db, search.id) == []

    def test_empty_search_short_circuits(self, db: Session, inquiry_with_two_searches):
        _, _, sb_id = inquiry_with_two_searches
        # No persons on this search.
        assert build_links_for_search(db, sb_id) == []

    def test_no_siblings_means_no_links(self, db: Session, inquiry_with_two_searches):
        _, sa_id, _ = inquiry_with_two_searches
        _make_person(db, search_id=sa_id, cpfs=["12345678909"])
        # Only one search has persons; nothing to link against.
        assert build_links_for_search(db, sa_id) == []


@pytest.mark.unit
class TestGetCanonicalPerson:
    def test_isolated_person_resolves_to_self(self, db: Session, inquiry_with_two_searches):
        _, sa_id, _ = inquiry_with_two_searches
        person = _make_person(db, search_id=sa_id)
        assert get_canonical_person(db, person.id) == person.id

    def test_two_linked_persons_share_minimum_id(self, db: Session, inquiry_with_two_searches):
        _, sa_id, sb_id = inquiry_with_two_searches
        a = _make_person(db, search_id=sa_id, cpfs=["12345678909"])
        b = _make_person(db, search_id=sb_id, cpfs=["12345678909"])
        build_links_for_search(db, sb_id)

        canonical = min(a.id, b.id)
        assert get_canonical_person(db, a.id) == canonical
        assert get_canonical_person(db, b.id) == canonical

    def test_transitive_link_resolves_to_root(self, db: Session, inquiry_with_two_searches):
        """A↔B and B↔C implies A,B,C all map to canonical=min(A,B,C)."""
        inquiry_id, sa_id, sb_id = inquiry_with_two_searches
        # Add a third sibling search so transitive links are possible.
        sc = Search(inquiry_id=inquiry_id, query="c")
        db.add(sc)
        db.flush()
        sc_id = sc.id

        a = _make_person(db, search_id=sa_id, cpfs=["11111111111"])
        b = _make_person(db, search_id=sb_id, cpfs=["11111111111"])
        c = _make_person(db, search_id=sc_id, emails=["x@y.z"])

        # Manually create the b↔c edge using a non-cpf identifier.
        b.emails = ["x@y.z"]
        db.flush()
        build_links_for_search(db, sb_id)
        build_links_for_search(db, sc_id)

        canonical = min(a.id, b.id, c.id)
        for pid in (a.id, b.id, c.id):
            assert get_canonical_person(db, pid) == canonical


@pytest.mark.unit
class TestPriorityOrder:
    def test_cpf_wins_over_surname(self, db: Session, inquiry_with_two_searches):
        """Both rules would match — pin that the cpf_exact label wins
        because the priority order is identifier > name."""
        _, sa_id, sb_id = inquiry_with_two_searches
        _make_person(
            db,
            search_id=sa_id,
            full_name="João Silva",
            first_name="João",
            surname="Silva",
            cpfs=["12345678909"],
        )
        _make_person(
            db,
            search_id=sb_id,
            full_name="João Silva",
            first_name="João",
            surname="Silva",
            cpfs=["12345678909"],
        )
        build_links_for_search(db, sb_id)
        link = db.query(PersonLink).first()
        assert link is not None
        assert link.algorithm == "cpf_exact"
        assert float(link.similarity_score) == 1.0
