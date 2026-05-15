"""Unit tests for :mod:`src.investigation.router` — issue #216.

Mirrors the structure of ``test_orchestration_router.py::TestListSearches``:
multi-user fixture, swappable current user, RBAC matrix coverage. The
RBAC scope clause we exercise is the one this PR implements — inquiries
visible by linkage through ``Search.created_by`` rather than by
``Inquiry.responsible_agent_id`` — because the implicit-create flow
(#214) leaves ``responsible_agent_id`` NULL.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database.connection import Base
from database.models import AuditLog, Inquiry, Search, Team, User
from src.auth.dependencies import get_current_user, get_db
from src.main import create_app


@pytest.fixture
def list_app_client() -> Iterator[tuple[TestClient, sessionmaker, dict[str, int]]]:
    """Multi-user fixture for ``GET /api/inquiries`` RBAC tests.

    Seeds two teams + four users (one INVESTIGATOR per team, one
    SUPERVISOR on team A, one ADMINISTRATOR with no team), and three
    inquiries linked to varied search creators so each role's
    visibility can be asserted independently of the search-list rules.
    """
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)

    def _override_get_db() -> Iterator[Session]:
        session = SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    seed = SessionLocal()
    team_a = Team(name="Team A")
    team_b = Team(name="Team B")
    seed.add_all([team_a, team_b])
    seed.flush()

    investigator_a = User(
        name="Investigator A",
        email="inv-a@example.com",
        password_hash="x",
        role="INVESTIGATOR",
        status="active",
        team_id=team_a.id,
    )
    investigator_b = User(
        name="Investigator B",
        email="inv-b@example.com",
        password_hash="x",
        role="INVESTIGATOR",
        status="active",
        team_id=team_b.id,
    )
    supervisor_a = User(
        name="Supervisor A",
        email="sup-a@example.com",
        password_hash="x",
        role="SUPERVISOR",
        status="active",
        team_id=team_a.id,
    )
    administrator = User(
        name="Administrator",
        email="admin@example.com",
        password_hash="x",
        role="ADMINISTRATOR",
        status="active",
        team_id=None,
    )
    seed.add_all([investigator_a, investigator_b, supervisor_a, administrator])
    seed.flush()

    # Three inquiries, each linked to a search by exactly one user.
    # Investigator-A's inquiry: code starts with "ALPHA".
    # Investigator-B's inquiry: code starts with "BRAVO".
    # Administrator's inquiry: code starts with "DELTA" — no other
    # user has ever searched this one, so only ADMINISTRATOR sees it.
    inquiry_a = Inquiry(code="ALPHA-2026.0001.00001.0001", status="open")
    inquiry_b = Inquiry(code="BRAVO-2026.0001.00002.0001", status="closed")
    inquiry_d = Inquiry(code="DELTA-2026.0001.00003.0001", status="open")
    seed.add_all([inquiry_a, inquiry_b, inquiry_d])
    seed.flush()

    # Search dispatch ↔ inquiry linkage.
    search_inv_a = Search(inquiry_id=inquiry_a.id, query="alpha", created_by=investigator_a.id, status="completed")
    search_inv_b = Search(inquiry_id=inquiry_b.id, query="bravo", created_by=investigator_b.id, status="dispatched")
    search_admin = Search(inquiry_id=inquiry_d.id, query="delta", created_by=administrator.id, status="running")
    seed.add_all([search_inv_a, search_inv_b, search_admin])
    seed.commit()

    user_ids = {
        "investigator_a": investigator_a.id,
        "investigator_b": investigator_b.id,
        "supervisor_a": supervisor_a.id,
        "administrator": administrator.id,
    }
    inquiry_ids = {
        "alpha": inquiry_a.id,
        "bravo": inquiry_b.id,
        "delta": inquiry_d.id,
    }
    seed.close()

    current_user_id = {"value": user_ids["investigator_a"]}

    def _override_current_user() -> User:
        s = SessionLocal()
        try:
            user = s.get(User, current_user_id["value"])
            assert user is not None
            return user
        finally:
            s.close()

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_current_user

    client = TestClient(app)

    def _set_current(role_key: str) -> None:
        current_user_id["value"] = user_ids[role_key]

    client.set_current_user = _set_current  # type: ignore[attr-defined]

    try:
        yield client, SessionLocal, {**user_ids, **inquiry_ids}
    finally:
        client.close()
        engine.dispose()


@pytest.mark.unit
class TestListInquiries:
    """Coverage for ``GET /api/inquiries`` (#216)."""

    def test_investigator_sees_only_inquiries_linked_to_own_searches(self, list_app_client):
        client, _, ids = list_app_client
        client.set_current_user("investigator_a")

        response = client.get("/api/inquiries")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == 1
        assert {row["id"] for row in body["items"]} == {ids["alpha"]}

    def test_supervisor_sees_own_plus_same_team(self, list_app_client):
        """Supervisor A is on Team A with Investigator A. Both ALPHA
        (Investigator A's search) and any inquiry linked through a
        same-team Search should surface."""
        client, _, ids = list_app_client
        client.set_current_user("supervisor_a")

        response = client.get("/api/inquiries")
        assert response.status_code == 200, response.text
        body = response.json()
        # ALPHA is linked via Investigator A (same team) — must surface.
        # BRAVO is linked via Investigator B (different team) — must NOT.
        # DELTA is admin-only — must NOT.
        ids_returned = {row["id"] for row in body["items"]}
        assert ids["alpha"] in ids_returned
        assert ids["bravo"] not in ids_returned
        assert ids["delta"] not in ids_returned

    def test_administrator_sees_everything(self, list_app_client):
        client, _, ids = list_app_client
        client.set_current_user("administrator")

        response = client.get("/api/inquiries")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == 3
        assert {row["id"] for row in body["items"]} == {
            ids["alpha"],
            ids["bravo"],
            ids["delta"],
        }

    def test_pagination_envelope_shape(self, list_app_client):
        client, _, _ = list_app_client
        client.set_current_user("administrator")

        response = client.get("/api/inquiries", params={"page": 1, "page_size": 2})
        assert response.status_code == 200, response.text
        body = response.json()
        assert set(body.keys()) == {"items", "total", "page", "page_size"}
        assert body["page"] == 1
        assert body["page_size"] == 2
        assert len(body["items"]) <= 2
        # Each item carries the canonical fields the frontend renders.
        for item in body["items"]:
            assert {"id", "code", "status", "created_at", "linked_search_count"} <= set(item.keys())

    def test_code_substring_filter(self, list_app_client):
        client, _, ids = list_app_client
        client.set_current_user("administrator")

        response = client.get("/api/inquiries", params={"code": "BRAVO"})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == 1
        assert body["items"][0]["id"] == ids["bravo"]

    def test_status_filter_invalid_returns_422(self, list_app_client):
        client, _, _ = list_app_client
        client.set_current_user("administrator")

        response = client.get("/api/inquiries", params={"status": "totally-invalid"})
        assert response.status_code == 422
        assert "invalid_status" in response.json()["detail"]

    def test_status_filter_open_returns_only_open(self, list_app_client):
        """Sanity check that a valid status filter actually narrows the
        result set rather than being silently ignored."""
        client, _, ids = list_app_client
        client.set_current_user("administrator")

        response = client.get("/api/inquiries", params={"status": "open"})
        assert response.status_code == 200, response.text
        body = response.json()
        # ALPHA + DELTA are open, BRAVO is closed → 2 expected.
        ids_returned = {row["id"] for row in body["items"]}
        assert ids["alpha"] in ids_returned
        assert ids["delta"] in ids_returned
        assert ids["bravo"] not in ids_returned

    def test_writes_inquiries_list_viewed_audit_row(self, list_app_client):
        """Every list view writes an audit row carrying the active
        filter set — matches the ``searches.list_viewed`` pattern so
        misuse (e.g. repeated cross-team scraping) is forensically
        traceable."""
        client, SessionLocal, _ = list_app_client
        client.set_current_user("administrator")
        client.get("/api/inquiries", params={"code": "ALPHA", "status": "open"})

        s = SessionLocal()
        try:
            rows = s.query(AuditLog).filter(AuditLog.action == "inquiries.list_viewed").all()
            assert len(rows) == 1
            payload = rows[0].payload
            assert payload["requester_role"] == "ADMINISTRATOR"
            assert payload["filters"]["code"] == "ALPHA"
            assert payload["filters"]["status"] == "open"
            assert payload["total"] == 1
        finally:
            s.close()
