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
from database.models import Inquiry, User
from src.auth.dependencies import get_current_user, get_db
from src.main import create_app
from src.orchestration.rate_limiter import ConcurrencyRateLimiter
from src.orchestration.router import get_dispatcher, get_rate_limiter

_VALID_CPF = "11144477735"
_VALID_INQUIRY = "0001-2026.0001.12345.0001"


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
        assert "cpf" in response.json()["detail"].lower()

    def test_returns_422_for_invalid_inquiry_number(self, app_client):
        client, _, _, _ = app_client
        body = {**_VALID_BODY, "inquiry_number": "WRONG-FORMAT"}
        response = client.post("/api/searches", json=body)
        assert response.status_code == 422
        assert "inquiry_number" in response.json()["detail"].lower()

    def test_returns_404_for_unknown_inquiry(self, app_client):
        client, _, _, _ = app_client
        body = {**_VALID_BODY, "inquiry_number": "9999-2099.9999.99999.9999"}
        response = client.post("/api/searches", json=body)
        assert response.status_code == 404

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
