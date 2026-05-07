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


# Issue #231 — health-status gate.
def test_broken_sources_dropped_unconditionally(db: Session):
    """``health_status="BROKEN"`` always drops the source from
    fan-out, regardless of operator config. The companion helper
    ``select_sources_for_query_with_health_audit`` carries the dropped
    Source out so the orchestrator can audit the skip."""
    from src.scrapers.service import select_sources_for_query_with_health_audit

    healthy = _seed(db, name="alive", supports=["NAME"])
    broken = _seed(db, name="dead", supports=["NAME"])
    broken.health_status = "BROKEN"
    db.flush()

    eligible = select_sources_for_query(db, intent_type="NAME", caller_role="INVESTIGATOR")
    assert [s.name for s in eligible] == ["alive"]

    eligible, skipped = select_sources_for_query_with_health_audit(db, intent_type="NAME", caller_role="INVESTIGATOR")
    assert [s.name for s in eligible] == ["alive"]
    assert [s.name for s in skipped] == ["dead"]
    assert eligible[0].id == healthy.id


def test_degraded_sources_dropped_by_default(db: Session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("ORCH_FANOUT_INCLUDE_DEGRADED", raising=False)
    _seed(db, name="alive", supports=["NAME"])
    degraded = _seed(db, name="slow", supports=["NAME"])
    degraded.health_status = "DEGRADED"
    db.flush()

    rows = select_sources_for_query(db, intent_type="NAME", caller_role="INVESTIGATOR")
    assert [s.name for s in rows] == ["alive"]


def test_degraded_sources_included_when_env_set(db: Session, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ORCH_FANOUT_INCLUDE_DEGRADED", "true")
    _seed(db, name="alive", supports=["NAME"])
    degraded = _seed(db, name="slow", supports=["NAME"])
    degraded.health_status = "DEGRADED"
    db.flush()

    rows = select_sources_for_query(db, intent_type="NAME", caller_role="INVESTIGATOR")
    assert sorted(s.name for s in rows) == ["alive", "slow"]


def test_unknown_health_passes_through(db: Session):
    """Fresh-boot Sources have ``health_status="UNKNOWN"`` until their
    first scrape. Those participate in fan-out — no telemetry yet
    doesn't mean broken."""
    fresh = _seed(db, name="fresh", supports=["NAME"])
    fresh.health_status = "UNKNOWN"
    db.flush()

    rows = select_sources_for_query(db, intent_type="NAME", caller_role="INVESTIGATOR")
    assert [s.name for s in rows] == ["fresh"]


def test_health_audit_separates_intent_role_drops_from_health_drops(db: Session):
    """The audit-helper variant only carries ``skipped_unhealthy`` for
    sources that PASSED intent + role + residential and were dropped
    JUST by the health gate. Sources dropped at an earlier stage (wrong
    intent, wrong role) don't show up in either return — they're not
    surprising signals worth auditing per-search."""
    from src.scrapers.service import select_sources_for_query_with_health_audit

    # Wrong intent — never shows up either side.
    _seed(db, name="email_only", supports=["EMAIL"])
    # Wrong role — never shows up either side (LGPD warrant gate is
    # silent in production).
    _seed(db, name="role_gated", supports=["NAME"], requires_role="SUPERVISOR")
    # Right intent + role, but BROKEN — lands in skipped_unhealthy.
    broken = _seed(db, name="broken_match", supports=["NAME"])
    broken.health_status = "BROKEN"
    # Eligible passthrough.
    _seed(db, name="ok_match", supports=["NAME"])
    db.flush()

    eligible, skipped = select_sources_for_query_with_health_audit(db, intent_type="NAME", caller_role="INVESTIGATOR")
    assert [s.name for s in eligible] == ["ok_match"]
    assert [s.name for s in skipped] == ["broken_match"]
