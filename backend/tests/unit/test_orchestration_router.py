"""Unit tests for :mod:`src.orchestration.router` (issue #21)."""

from __future__ import annotations

from collections.abc import Iterator

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database.connection import Base
from database.models import AuditLog, Dossier, Inquiry, Search, Team, User
from src.auth.dependencies import get_current_user, get_db
from src.main import create_app
from src.orchestration.rate_limiter import ConcurrencyRateLimiter
from src.orchestration.router import get_dispatcher, get_rate_limiter

_VALID_CPF = "11144477735"
_VALID_INQUIRY = "1234/2026"


@pytest.mark.unit
def test_get_dispatcher_default_is_none() -> None:
    """The default dispatcher is None so the real fan-out runs (issue #256).

    Pre-#256, this returned ``run_pipeline`` (the legacy single-payload ETL
    stub) and bypassed ``_fan_out_to_scrapers`` in production. Tests that
    need the legacy path inject a stub via ``app.dependency_overrides``.
    """
    assert get_dispatcher() is None


@pytest.fixture
def app_client() -> Iterator[tuple[TestClient, sessionmaker, User, list]]:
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
    user = User(
        name="Agent",
        email="agent@example.com",
        password_hash="placeholder",
        role="INVESTIGATOR",
        status="active",
    )
    inquiry = Inquiry(code=_VALID_INQUIRY)
    seed.add_all([user, inquiry])
    seed.commit()
    seed.refresh(user)
    user_id = user.id
    seed.close()

    def _override_current_user() -> User:
        s = SessionLocal()
        try:
            return s.get(User, user_id)
        finally:
            s.close()

    # Recording dispatcher so tests can assert that the orchestrator
    # didn't actually fire Celery against the real ETL chain.
    dispatch_calls: list[dict] = []

    def _recording_dispatcher() -> object:
        return lambda payload: dispatch_calls.append(payload)

    # Shared rate limiter so a follow-up test can poke its counter.
    shared_limiter = ConcurrencyRateLimiter(
        client=fakeredis.FakeRedis(decode_responses=True),
        max_concurrent=10,
    )

    def _shared_limiter_factory() -> ConcurrencyRateLimiter:
        return shared_limiter

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_current_user
    app.dependency_overrides[get_rate_limiter] = _shared_limiter_factory
    app.dependency_overrides[get_dispatcher] = _recording_dispatcher

    client = TestClient(app)
    try:
        with SessionLocal() as s:
            user_attached = s.get(User, user_id)
            assert user_attached is not None
            yield client, SessionLocal, user_attached, dispatch_calls
    finally:
        client.close()
        engine.dispose()


_VALID_BODY = {
    "cpf": _VALID_CPF,
    "inquiry_number": _VALID_INQUIRY,
    "criterios": [],
}


@pytest.mark.unit
class TestPostSearches:
    def test_returns_202_on_valid_input(self, app_client):
        client, _, _, dispatch_calls = app_client
        response = client.post("/api/searches", json=_VALID_BODY)
        assert response.status_code == 202
        body = response.json()
        assert body["search_id"] > 0
        assert body["status_url"].endswith("/status")
        assert body["stream_url"].startswith("/api/events/stream")
        # Dispatcher actually fired (the ETL hand-off is wired).
        assert len(dispatch_calls) == 1

    def test_returns_422_for_invalid_cpf(self, app_client):
        client, _, _, _ = app_client
        body = {**_VALID_BODY, "cpf": "00000000000"}  # repdigit
        response = client.post("/api/searches", json=body)
        assert response.status_code == 422
        assert response.json()["detail"] == "invalid_cpf"

    def test_returns_422_for_invalid_inquiry_number(self, app_client):
        client, _, _, _ = app_client
        body = {**_VALID_BODY, "inquiry_number": "WRONG-FORMAT"}
        response = client.post("/api/searches", json=body)
        assert response.status_code == 422
        assert response.json()["detail"] == "invalid_inquiry_number"

    def test_auto_creates_inquiry_on_first_reference(self, app_client):
        """Issue #214 — a valid-format inquiry number that doesn't yet
        exist must mint the Inquiry row implicitly and dispatch the
        search (no 404)."""
        client, SessionLocal, _, _ = app_client
        new_code = "9999-2099.9999.99999.9999"
        body = {**_VALID_BODY, "inquiry_number": new_code}

        response = client.post("/api/searches", json=body)
        assert response.status_code == 202, response.text
        assert response.json()["search_id"] > 0

        s = SessionLocal()
        try:
            inquiry = s.query(Inquiry).filter(Inquiry.code == new_code).one()
            search = s.get(Search, response.json()["search_id"])
            assert search is not None
            assert search.inquiry_id == inquiry.id
        finally:
            s.close()

    def test_returns_429_when_rate_limit_exceeded(self, app_client):
        client, SessionLocal, _, _ = app_client

        # Seed 10 alternative inquiries so each search has a distinct
        # target — exhausts the cap.
        s = SessionLocal()
        try:
            for i in range(10):
                s.add(Inquiry(code=f"0001-2026.0001.{i:05d}.0001"))
            s.commit()
        finally:
            s.close()

        for i in range(10):
            body = {**_VALID_BODY, "inquiry_number": f"0001-2026.0001.{i:05d}.0001"}
            assert client.post("/api/searches", json=body).status_code == 202

        # 11th request hits the cap.
        s = SessionLocal()
        try:
            s.add(Inquiry(code="0001-2026.0001.99999.0001"))
            s.commit()
        finally:
            s.close()
        body = {**_VALID_BODY, "inquiry_number": "0001-2026.0001.99999.0001"}
        response = client.post("/api/searches", json=body)
        assert response.status_code == 429
        assert response.json()["detail"] == "rate_limit_exceeded"

    def test_returns_401_without_authentication(self, app_client):
        from src.auth.dependencies import get_current_user as gcu

        client, _, _, _ = app_client
        client.app.dependency_overrides.pop(gcu, None)
        response = client.post("/api/searches", json=_VALID_BODY)
        assert response.status_code == 401

    def test_pydantic_rejects_missing_inquiry_number(self, app_client):
        client, _, _, _ = app_client
        body = {"cpf": _VALID_CPF, "criterios": []}  # no inquiry_number
        response = client.post("/api/searches", json=body)
        # Pydantic returns 422 for missing required fields.
        assert response.status_code == 422

    def test_pydantic_rejects_extra_fields(self, app_client):
        client, _, _, _ = app_client
        body = {**_VALID_BODY, "extra_field": "should_be_rejected"}
        response = client.post("/api/searches", json=body)
        assert response.status_code == 422

    def test_returns_202_with_only_criterios_no_cpf(self, app_client):
        """Issues #14/#63/#64 — the form submits any single search term;
        a name-only request must succeed when CPF is omitted."""
        client, _, _, dispatch_calls = app_client
        body = {
            "inquiry_number": _VALID_INQUIRY,
            "criterios": [{"criterion_type": "name", "criterion_value": "Joana da Silva"}],
        }
        response = client.post("/api/searches", json=body)
        assert response.status_code == 202, response.text
        assert response.json()["search_id"] > 0
        assert len(dispatch_calls) == 1
        # Dispatch payload should NOT include a cpf key when CPF wasn't
        # supplied — workers branch on key presence.
        assert "cpf" not in dispatch_calls[0]["raw_payload"]

    def test_returns_202_with_explicit_null_cpf(self, app_client):
        """Frontend may serialise the cleared CPF field as ``null``; that
        path must still validate as long as a criterion is present."""
        client, _, _, _ = app_client
        body = {
            "cpf": None,
            "inquiry_number": _VALID_INQUIRY,
            "criterios": [{"criterion_type": "email", "criterion_value": "j@example.com"}],
        }
        response = client.post("/api/searches", json=body)
        assert response.status_code == 202, response.text

    def test_returns_422_when_no_search_term_provided(self, app_client):
        """At-least-one rule: empty CPF + empty criterios must 422 with
        the canonical error code so the frontend can render a friendly
        inline message."""
        client, _, _, _ = app_client
        body = {"inquiry_number": _VALID_INQUIRY, "criterios": []}
        response = client.post("/api/searches", json=body)
        assert response.status_code == 422
        # Pydantic's error envelope wraps the ValueError message.
        assert "at_least_one_search_term_required" in response.text

    def test_returns_422_when_cpf_blank_and_criterios_empty(self, app_client):
        """A blank string CPF (e.g. user submits whitespace) is not a
        valid search term — must 422."""
        client, _, _, _ = app_client
        body = {"cpf": "   ", "inquiry_number": _VALID_INQUIRY, "criterios": []}
        response = client.post("/api/searches", json=body)
        assert response.status_code == 422
        assert "at_least_one_search_term_required" in response.text


@pytest.mark.unit
class TestGetSearchStatus:
    def test_returns_200_with_orchestrator_view(self, app_client):
        client, _, _, _ = app_client
        # Start a search so the row exists.
        post = client.post("/api/searches", json=_VALID_BODY)
        assert post.status_code == 202
        search_id = post.json()["search_id"]

        response = client.get(f"/api/searches/{search_id}/status")
        assert response.status_code == 200
        body = response.json()
        assert body["search_id"] == search_id
        assert body["status"] in {"dispatched", "running", "completed", "partial"}
        # Workers field always present, even when empty.
        assert "workers" in body
        # Audit trail includes the orchestrator dispatch entry.
        actions = [row["action"] for row in body["audit_trail"]]
        assert "search.orchestrate.dispatch" in actions

    def test_returns_404_for_unknown_search(self, app_client):
        client, _, _, _ = app_client
        response = client.get("/api/searches/9999/status")
        assert response.status_code == 404

    def test_returns_403_for_non_owner(self, app_client):
        client, SessionLocal, _, _ = app_client
        # Search owned by a different user.
        from database.models import Search

        s = SessionLocal()
        try:
            from database.models import Inquiry

            inquiry = Inquiry(code="INQ-FOREIGN")
            s.add(inquiry)
            s.flush()
            foreign_search = Search(inquiry_id=inquiry.id, query="foreign", created_by=9999)
            s.add(foreign_search)
            s.commit()
            foreign_id = foreign_search.id
        finally:
            s.close()

        response = client.get(f"/api/searches/{foreign_id}/status")
        assert response.status_code == 403


@pytest.mark.unit
class TestGetSearchResults:
    def test_returns_409_while_search_is_dispatched(self, app_client):
        client, _, _, _ = app_client
        post = client.post("/api/searches", json=_VALID_BODY)
        search_id = post.json()["search_id"]

        response = client.get(f"/api/searches/{search_id}/results")
        # Newly-dispatched searches aren't ready — client should keep
        # polling rather than treating it as a permanent failure.
        assert response.status_code == 409

    def test_returns_200_when_search_is_completed(self, app_client):
        client, SessionLocal, _, _ = app_client
        post = client.post("/api/searches", json=_VALID_BODY)
        search_id = post.json()["search_id"]

        # Manually mark the search completed (the real ETL chain
        # would do this asynchronously).
        s = SessionLocal()
        try:
            from database.models import Search

            search = s.get(Search, search_id)
            assert search is not None
            search.status = "completed"
            s.commit()
        finally:
            s.close()

        response = client.get(f"/api/searches/{search_id}/results")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "completed"
        assert body["search"]["id"] == search_id
        # Issue #56 — persons key is always present (empty list when
        # no entities have been extracted yet).
        assert "persons" in body
        assert body["persons"] == []

    def test_results_persons_ordered_by_confidence_desc(self, app_client):
        """Issue #56 — when a search has Person rows, the results endpoint
        returns them ordered by confidence_score DESC so the default
        UI sort matches the API order without a client-side resort."""
        from decimal import Decimal

        from database.models import Person, Search

        client, SessionLocal, _, _ = app_client
        post = client.post("/api/searches", json=_VALID_BODY)
        search_id = post.json()["search_id"]

        s = SessionLocal()
        try:
            search = s.get(Search, search_id)
            assert search is not None
            search.status = "completed"
            # Insert with intentionally unsorted scores so the test
            # actually proves the ORDER BY rather than the insertion
            # order coinciding with desc.
            s.add_all(
                [
                    Person(
                        search_id=search_id,
                        full_name_normalized="Maria Souza",
                        name_dedup_key="maria-souza",
                        confidence_score=Decimal("0.620"),
                        emails=["maria@example.com"],
                        extras={"_sources": ["dodf"]},
                    ),
                    Person(
                        search_id=search_id,
                        full_name_normalized="Joao Silva",
                        name_dedup_key="joao-silva",
                        confidence_score=Decimal("0.940"),
                        emails=["joao@example.com"],
                        extras={"_sources": ["dodf", "jusbrasil"]},
                    ),
                    Person(
                        search_id=search_id,
                        full_name_normalized="Anonimo",
                        name_dedup_key="anonimo",
                        confidence_score=Decimal("0.180"),
                    ),
                ]
            )
            s.commit()
        finally:
            s.close()

        response = client.get(f"/api/searches/{search_id}/results")
        assert response.status_code == 200
        persons = response.json()["persons"]
        assert len(persons) == 3
        # Ordering is desc by confidence_score; ties broken by id desc.
        scores = [p["confidence_score"] for p in persons]
        assert scores == sorted(scores, reverse=True)
        # confidence_score is plain float on the wire (not Decimal-as-string).
        assert all(isinstance(s, float) for s in scores)
        # The shape carries the fields the frontend consumes.
        top = persons[0]
        assert top["full_name_normalized"] == "Joao Silva"
        assert top["emails"] == ["joao@example.com"]
        assert top["names_aliases"] == []
        # Issue #221 — ``sources`` exposes the scrapers that contributed
        # to this person's confidence score. Always a list (empty when
        # the row never accumulated source attribution).
        assert top["sources"] == ["dodf", "jusbrasil"]
        anon = next(p for p in persons if p["full_name_normalized"] == "Anonimo")
        assert anon["sources"] == []

    def test_returns_404_for_unknown_search(self, app_client):
        client, _, _, _ = app_client
        response = client.get("/api/searches/9999/results")
        assert response.status_code == 404

    def test_returns_403_for_non_owner(self, app_client):
        client, SessionLocal, _, _ = app_client
        from database.models import Inquiry, Search

        s = SessionLocal()
        try:
            inquiry = Inquiry(code="INQ-FOREIGN-RES")
            s.add(inquiry)
            s.flush()
            foreign_search = Search(
                inquiry_id=inquiry.id,
                query="foreign",
                created_by=9999,
                status="completed",
            )
            s.add(foreign_search)
            s.commit()
            foreign_id = foreign_search.id
        finally:
            s.close()

        response = client.get(f"/api/searches/{foreign_id}/results")
        assert response.status_code == 403


@pytest.fixture
def list_app_client() -> Iterator[tuple[TestClient, sessionmaker, dict[str, int]]]:
    """Multi-user fixture for the GET /api/searches RBAC matrix (#176).

    Seeds two teams and four users (one INVESTIGATOR per team, one
    SUPERVISOR on team A, one ADMINISTRATOR with no team), plus four
    searches owned by varied combinations so each role's visibility can
    be asserted. The "current user" is swappable by patching the
    ``get_current_user`` override directly.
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

    inquiry = Inquiry(code="INQ-LIST-RBAC")
    seed.add(inquiry)
    seed.flush()

    # Three searches across two teams + one ownerless ADMIN-created row.
    search_inv_a = Search(inquiry_id=inquiry.id, query="alpha", created_by=investigator_a.id, status="completed")
    search_inv_b = Search(inquiry_id=inquiry.id, query="bravo", created_by=investigator_b.id, status="dispatched")
    search_sup_a = Search(inquiry_id=inquiry.id, query="charlie", created_by=supervisor_a.id, status="failed")
    search_admin = Search(inquiry_id=inquiry.id, query="delta", created_by=administrator.id, status="running")
    seed.add_all([search_inv_a, search_inv_b, search_sup_a, search_admin])
    seed.flush()

    # Attach a dossier to one investigator-A search to verify the
    # deep-link column comes through.
    seed.add(
        Dossier(
            search_id=search_inv_a.id,
            generated_by=investigator_a.id,
            status="FINAL",
            classification="PUBLIC",
            size_bytes=10,
            storage_path="path/x",
            sha256="0" * 64,
        )
    )
    seed.commit()

    user_ids = {
        "investigator_a": investigator_a.id,
        "investigator_b": investigator_b.id,
        "supervisor_a": supervisor_a.id,
        "administrator": administrator.id,
    }
    search_ids = {
        "search_inv_a": search_inv_a.id,
        "search_inv_b": search_inv_b.id,
        "search_sup_a": search_sup_a.id,
        "search_admin": search_admin.id,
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
        yield client, SessionLocal, {**user_ids, **search_ids}
    finally:
        client.close()
        engine.dispose()


@pytest.mark.unit
class TestListSearches:
    """Coverage for ``GET /api/searches`` (#176)."""

    def test_investigator_sees_only_own_searches(self, list_app_client):
        client, _, ids = list_app_client
        client.set_current_user("investigator_a")

        response = client.get("/api/searches")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        assert {row["id"] for row in body["items"]} == {ids["search_inv_a"]}

    def test_supervisor_sees_own_plus_same_team(self, list_app_client):
        client, _, ids = list_app_client
        client.set_current_user("supervisor_a")

        response = client.get("/api/searches")
        assert response.status_code == 200
        body = response.json()
        # Investigator A is on the same team; investigator B is on team B.
        visible = {row["id"] for row in body["items"]}
        assert ids["search_inv_a"] in visible
        assert ids["search_sup_a"] in visible
        assert ids["search_inv_b"] not in visible
        assert ids["search_admin"] not in visible

    def test_administrator_sees_everything(self, list_app_client):
        client, _, ids = list_app_client
        client.set_current_user("administrator")

        response = client.get("/api/searches")
        assert response.status_code == 200
        assert response.json()["total"] == 4

    def test_pagination_envelope_shape(self, list_app_client):
        client, _, _ = list_app_client
        client.set_current_user("administrator")

        response = client.get("/api/searches?page=1&page_size=2")
        assert response.status_code == 200
        body = response.json()
        assert body["page"] == 1
        assert body["page_size"] == 2
        assert len(body["items"]) == 2
        assert body["total"] == 4

    def test_inquiry_number_filter_substring_match(self, list_app_client):
        client, _, _ = list_app_client
        client.set_current_user("administrator")

        response = client.get("/api/searches?inquiry_number=LIST-RBAC")
        assert response.status_code == 200
        assert response.json()["total"] == 4

        response = client.get("/api/searches?inquiry_number=NOPE")
        assert response.status_code == 200
        assert response.json()["total"] == 0

    def test_status_filter_invalid_returns_422(self, list_app_client):
        client, _, _ = list_app_client
        client.set_current_user("administrator")

        response = client.get("/api/searches?status=bogus")
        assert response.status_code == 422
        assert "invalid_status" in response.json()["detail"]

    def test_status_filter_completed_returns_only_completed(self, list_app_client):
        client, _, ids = list_app_client
        client.set_current_user("administrator")

        response = client.get("/api/searches?status=completed")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        assert body["items"][0]["id"] == ids["search_inv_a"]

    def test_dossier_id_present_when_search_has_dossier(self, list_app_client):
        client, _, ids = list_app_client
        client.set_current_user("administrator")

        response = client.get("/api/searches")
        assert response.status_code == 200
        rows_by_id = {row["id"]: row for row in response.json()["items"]}
        assert rows_by_id[ids["search_inv_a"]]["dossier_id"] is not None
        assert rows_by_id[ids["search_inv_b"]]["dossier_id"] is None

    def test_writes_searches_list_viewed_audit_row(self, list_app_client):
        client, SessionLocal, _ = list_app_client
        client.set_current_user("supervisor_a")

        response = client.get("/api/searches?status=completed")
        assert response.status_code == 200

        s = SessionLocal()
        try:
            rows = s.query(AuditLog).filter(AuditLog.action == "searches.list_viewed").all()
            assert len(rows) == 1
            payload = rows[0].payload
            assert payload["filters"]["status"] == "completed"
            assert payload["requester_role"] == "SUPERVISOR"
            assert payload["page"] == 1
        finally:
            s.close()

    def test_supervisor_with_no_team_falls_back_to_own_only(self, list_app_client):
        client, SessionLocal, ids = list_app_client

        # Strip the supervisor's team_id so the defensive own-only
        # fallback kicks in.
        s = SessionLocal()
        try:
            sup = s.get(User, ids["supervisor_a"])
            assert sup is not None
            sup.team_id = None
            s.commit()
        finally:
            s.close()

        client.set_current_user("supervisor_a")
        response = client.get("/api/searches")
        assert response.status_code == 200
        visible = {row["id"] for row in response.json()["items"]}
        assert visible == {ids["search_sup_a"]}
