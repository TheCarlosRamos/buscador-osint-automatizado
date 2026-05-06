"""Unit tests for :func:`src.scrapers.service.select_sources_for_query` (#197).

Source-table-driven plugin selection: backend filters Source rows in
pure SQL/Python without importing the workers' plugin registry. The
filter combines: ``is_active``, ``intent_type in supports``, the role
hierarchy, and the residential-proxy gate.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import Source
from src.scrapers.service import select_sources_for_query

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


def _seed(
    db: Session,
    *,
    name: str,
    supports: list[str],
    requires_role: str = "INVESTIGATOR",
    is_active: bool = True,
    needs_browser: bool = False,
    requires_residential_proxy: bool = False,
    priority: int = 0,
) -> Source:
    s = Source(
        name=name,
        type="engine",
        is_active=is_active,
        priority=priority,
        health_status="ACTIVE",
        supports=list(supports),
        requires_role=requires_role,
        needs_browser=needs_browser,
        requires_residential_proxy=requires_residential_proxy,
    )
    db.add(s)
    db.flush()
    return s


def test_returns_only_sources_supporting_the_intent(db: Session):
    _seed(db, name="alpha", supports=["NAME"])
    _seed(db, name="beta", supports=["EMAIL"])
    _seed(db, name="gamma", supports=["NAME", "CPF"])

    rows = select_sources_for_query(db, intent_type="NAME", caller_role="INVESTIGATOR")
    assert sorted(r.name for r in rows) == ["alpha", "gamma"]


def test_drops_inactive_sources(db: Session):
    _seed(db, name="alpha", supports=["NAME"], is_active=True)
    _seed(db, name="beta", supports=["NAME"], is_active=False)

    rows = select_sources_for_query(db, intent_type="NAME", caller_role="INVESTIGATOR")
    assert [r.name for r in rows] == ["alpha"]


def test_role_hierarchy_blocks_below_required(db: Session):
    """An INVESTIGATOR caller never reaches a SUPERVISOR-only source —
    the LGPD warrant gate. SUPERVISOR + ADMINISTRATOR see it."""
    _seed(db, name="open", supports=["CPF"], requires_role="INVESTIGATOR")
    _seed(db, name="restricted", supports=["CPF"], requires_role="SUPERVISOR")

    investigator_view = select_sources_for_query(db, intent_type="CPF", caller_role="INVESTIGATOR")
    assert [r.name for r in investigator_view] == ["open"]

    supervisor_view = select_sources_for_query(db, intent_type="CPF", caller_role="SUPERVISOR")
    assert sorted(r.name for r in supervisor_view) == ["open", "restricted"]


def test_unknown_role_treated_as_lowest(db: Session):
    """A garbage role string must not grant escalated access — fail
    closed."""
    _seed(db, name="open", supports=["NAME"], requires_role="INVESTIGATOR")
    _seed(db, name="restricted", supports=["NAME"], requires_role="ADMINISTRATOR")

    rows = select_sources_for_query(db, intent_type="NAME", caller_role="GOD_MODE")
    assert [r.name for r in rows] == ["open"]


def test_residential_gate_blocks_when_env_unset(db: Session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("RESIDENTIAL_PROXY_ENABLED", raising=False)
    _seed(db, name="datacenter_ok", supports=["NAME"])
    _seed(db, name="needs_residential", supports=["NAME"], requires_residential_proxy=True)

    rows = select_sources_for_query(db, intent_type="NAME", caller_role="INVESTIGATOR")
    assert [r.name for r in rows] == ["datacenter_ok"]


def test_residential_gate_passes_when_env_set(db: Session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RESIDENTIAL_PROXY_ENABLED", "true")
    _seed(db, name="datacenter_ok", supports=["NAME"])
    _seed(db, name="needs_residential", supports=["NAME"], requires_residential_proxy=True)

    rows = select_sources_for_query(db, intent_type="NAME", caller_role="INVESTIGATOR")
    assert sorted(r.name for r in rows) == ["datacenter_ok", "needs_residential"]


def test_results_ordered_by_priority_desc_then_name(db: Session):
    _seed(db, name="zeta", supports=["NAME"], priority=5)
    _seed(db, name="alpha", supports=["NAME"], priority=10)
    _seed(db, name="beta", supports=["NAME"], priority=10)

    rows = select_sources_for_query(db, intent_type="NAME", caller_role="INVESTIGATOR")
    # Priority DESC, ties broken by name ASC for determinism.
    assert [r.name for r in rows] == ["alpha", "beta", "zeta"]


def test_intent_type_is_case_insensitive(db: Session):
    _seed(db, name="alpha", supports=["NAME"])
    rows = select_sources_for_query(db, intent_type="name", caller_role="INVESTIGATOR")
    assert [r.name for r in rows] == ["alpha"]


def test_empty_supports_never_matches(db: Session):
    """A pre-#197 row registered without plugin metadata (empty
    ``supports``) doesn't match any intent. Operators see the row
    in the dashboard and re-register on the next worker boot."""
    _seed(db, name="legacy", supports=[])
    rows = select_sources_for_query(db, intent_type="NAME", caller_role="INVESTIGATOR")
    assert rows == []
