"""Unit tests for :mod:`src.audit.router` (issue #177)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database.connection import Base
from database.models import AuditLog, Team, User
from src.audit.hash_chain import CHAIN_START_SENTINEL, compute_row_hash, serialize_audit_row
from src.auth.dependencies import get_current_user, get_db
from src.main import create_app


def _seal_audit_row_hash(row: AuditLog, prev_hash: str) -> str:
    """Set ``prev_hash`` / ``row_hash`` on ``row`` so it matches the global chain algorithm."""
    row.prev_hash = prev_hash
    digest = compute_row_hash(prev_hash, serialize_audit_row(row))
    row.row_hash = digest
    return digest


@pytest.fixture
def app_client() -> Iterator[tuple[TestClient, sessionmaker, dict[str, int]]]:
    """Multi-user / multi-team fixture for the audit-log RBAC matrix.

    Seeds two teams, three users (one INVESTIGATOR, one SUPERVISOR on
    team A, one ADMINISTRATOR with no team), and a small set of audit
    rows attributed to each — so the SUPERVISOR scope can be asserted
    against rows belonging to a same-team peer vs. cross-team rows.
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

    base = datetime.now(UTC) - timedelta(days=1)
    prev = CHAIN_START_SENTINEL
    seed_rows = [
        AuditLog(
            actor=f"user:{investigator_a.id}",
            action="dossier.create",
            user_id=investigator_a.id,
            entity_type="dossiers",
            entity_id="1",
            payload={"trace": "inv-a-row"},
            created_at=base + timedelta(minutes=10),
        ),
        AuditLog(
            actor=f"user:{investigator_b.id}",
            action="dossier.create",
            user_id=investigator_b.id,
            entity_type="dossiers",
            entity_id="2",
            payload={"trace": "inv-b-row"},
            created_at=base + timedelta(minutes=20),
        ),
        AuditLog(
            actor=f"user:{supervisor_a.id}",
            action="dossier.access_denied",
            user_id=supervisor_a.id,
            entity_type="dossiers",
            entity_id="3",
            payload={"trace": "sup-a-row"},
            created_at=base + timedelta(minutes=30),
        ),
        # System-emitted row (no user_id) — only ADMIN should see it.
        AuditLog(
            actor="system:etl",
            action="etl.start",
            user_id=None,
            entity_type="etl_runs",
            entity_id="42",
            payload={"trace": "system-row"},
            created_at=base + timedelta(minutes=40),
        ),
    ]
    for row in seed_rows:
        prev = _seal_audit_row_hash(row, prev)
    seed.add_all(seed_rows)
    seed.commit()

    user_ids = {
        "investigator_a": investigator_a.id,
        "investigator_b": investigator_b.id,
        "supervisor_a": supervisor_a.id,
        "administrator": administrator.id,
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
        yield client, SessionLocal, user_ids
    finally:
        client.close()
        engine.dispose()


@pytest.mark.unit
class TestListAuditLogs:
    def test_investigator_gets_403_and_writes_access_denied_audit_row(self, app_client):
        client, SessionLocal, _ = app_client
        client.set_current_user("investigator_a")

        response = client.get("/api/audit-logs")
        assert response.status_code == 403
        assert response.json()["detail"] == "insufficient_role"

        s = SessionLocal()
        try:
            denied = s.query(AuditLog).filter(AuditLog.action == "audit.access_denied").all()
            assert len(denied) == 1
            payload = denied[0].payload
            assert payload["requester_role"] == "INVESTIGATOR"
            assert payload["endpoint"] == "GET /api/audit-logs"
        finally:
            s.close()

    def test_administrator_sees_every_row(self, app_client):
        client, _, _ = app_client
        client.set_current_user("administrator")

        response = client.get("/api/audit-logs")
        assert response.status_code == 200
        body = response.json()
        # The audit.viewed row from this call is written AFTER the SELECT
        # so it doesn't show up in the response — that's by design.
        # The four seed rows must all be visible to ADMINISTRATOR.
        actions = {row["action"] for row in body["items"]}
        assert {"dossier.create", "dossier.access_denied", "etl.start"} <= actions
        assert body["total"] == 4

    def test_supervisor_scope_only_same_team_actors(self, app_client):
        client, _, ids = app_client
        client.set_current_user("supervisor_a")

        response = client.get("/api/audit-logs")
        assert response.status_code == 200
        body = response.json()

        seen_user_ids = {row["user_id"] for row in body["items"] if row["user_id"] is not None}
        # Investigator B (team B) and the system-emitted row must NOT
        # appear; investigator A (team A) and supervisor A (team A) and
        # the audit.viewed row this call wrote (also supervisor A) all
        # SHOULD appear.
        assert ids["investigator_b"] not in seen_user_ids
        assert ids["investigator_a"] in seen_user_ids
        assert ids["supervisor_a"] in seen_user_ids
        # System-emitted row (user_id IS NULL) is invisible to SUPERVISOR.
        actions = [row["action"] for row in body["items"]]
        assert "etl.start" not in actions

    def test_supervisor_with_no_team_sees_empty_set(self, app_client):
        client, SessionLocal, ids = app_client

        # Strip the supervisor's team so the defensive empty-set fallback kicks in.
        s = SessionLocal()
        try:
            sup = s.get(User, ids["supervisor_a"])
            assert sup is not None
            sup.team_id = None
            s.commit()
        finally:
            s.close()

        client.set_current_user("supervisor_a")
        response = client.get("/api/audit-logs")
        assert response.status_code == 200
        body = response.json()
        # Pre-existing rows are invisible — only the audit.viewed row
        # this very call just wrote (also supervisor A, no team) is
        # filtered out by the same defensive rule. Total stays 0.
        assert body["total"] == 0

    def test_filter_by_action(self, app_client):
        client, _, _ = app_client
        client.set_current_user("administrator")

        response = client.get("/api/audit-logs?action=etl.start")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        assert body["items"][0]["action"] == "etl.start"

    def test_filter_by_user_id_and_target_table(self, app_client):
        client, _, ids = app_client
        client.set_current_user("administrator")

        response = client.get(f"/api/audit-logs?user_id={ids['investigator_a']}&target_table=dossiers")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        assert body["items"][0]["user_id"] == ids["investigator_a"]
        assert body["items"][0]["target_table"] == "dossiers"

    def test_pagination_envelope_shape(self, app_client):
        client, _, _ = app_client
        client.set_current_user("administrator")

        response = client.get("/api/audit-logs?page=1&page_size=2")
        assert response.status_code == 200
        body = response.json()
        assert body["page"] == 1
        assert body["page_size"] == 2
        assert len(body["items"]) == 2

    def test_writes_audit_viewed_row_on_success(self, app_client):
        client, SessionLocal, _ = app_client
        client.set_current_user("administrator")

        response = client.get("/api/audit-logs?action=etl.start")
        assert response.status_code == 200

        s = SessionLocal()
        try:
            viewed = s.query(AuditLog).filter(AuditLog.action == "audit.viewed").all()
            assert len(viewed) == 1
            payload = viewed[0].payload
            assert payload["filters"]["action"] == "etl.start"
            assert payload["requester_role"] == "ADMINISTRATOR"
        finally:
            s.close()

    def test_response_includes_user_name_when_resolvable(self, app_client):
        client, _, ids = app_client
        client.set_current_user("administrator")

        response = client.get(f"/api/audit-logs?user_id={ids['investigator_a']}")
        assert response.status_code == 200
        body = response.json()
        assert body["items"][0]["user_name"] == "Investigator A"

    def test_response_user_name_null_for_system_actor(self, app_client):
        client, _, _ = app_client
        client.set_current_user("administrator")

        response = client.get("/api/audit-logs?action=etl.start")
        assert response.status_code == 200
        body = response.json()
        assert body["items"][0]["user_name"] is None
        assert body["items"][0]["actor"] == "system:etl"
