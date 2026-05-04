"""Unit tests for the dossier HTTP layer (issue #88).

Mirrors :mod:`tests.unit.test_orchestration_router`: a real ``create_app``
with ``dependency_overrides`` for ``get_db``, ``get_current_user``, and the
dossier dispatcher so the tests can assert that the worker was called
without standing up Celery.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database.connection import Base
from database.models import Dossier, Inquiry, Search, User
from src.auth.dependencies import get_current_user, get_db
from src.dossier.router import get_dossier_dispatcher
from src.main import create_app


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
    creator = User(
        name="Creator",
        email="creator@example.com",
        password_hash="placeholder",
        role="INVESTIGATOR",
        status="active",
    )
    seed.add(creator)
    seed.flush()
    inquiry = Inquiry(code="INQ-DOS-1")
    seed.add(inquiry)
    seed.flush()
    search = Search(inquiry_id=inquiry.id, query="*", status="completed", created_by=creator.id)
    seed.add(search)
    seed.commit()
    seed.refresh(creator)
    seed.refresh(search)
    creator_id = creator.id
    search_id = search.id
    seed.close()

    def _override_current_user() -> User:
        s = SessionLocal()
        try:
            return s.get(User, creator_id)
        finally:
            s.close()

    dispatch_calls: list[tuple] = []

    def _recording_dispatcher() -> object:
        return lambda *args: dispatch_calls.append(args)

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_current_user
    app.dependency_overrides[get_dossier_dispatcher] = _recording_dispatcher

    client = TestClient(app)
    try:
        with SessionLocal() as s:
            user_attached = s.get(User, creator_id)
            assert user_attached is not None
            # Stash the search_id on the user so tests can reach it.
            user_attached._test_search_id = search_id  # type: ignore[attr-defined]
            yield client, SessionLocal, user_attached, dispatch_calls
    finally:
        client.close()
        engine.dispose()


@pytest.mark.unit
class TestPostDossiers:
    def test_returns_202_with_stream_url(self, app_client) -> None:
        client, _SessionLocal, user, dispatch_calls = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        resp = client.post(
            "/api/dossiers",
            json={"search_id": search_id, "classification": "RESTRICTED"},
        )

        assert resp.status_code == 202
        body = resp.json()
        assert body == {
            "search_id": search_id,
            "status_url": f"/api/dossiers/{search_id}/status",
            "stream_url": f"/api/events/stream?search_id={search_id}",
        }
        # Worker must have been dispatched exactly once with the right args.
        assert dispatch_calls == [(search_id, user.id, "RESTRICTED")]

    def test_audits_the_request(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        resp = client.post(
            "/api/dossiers",
            json={"search_id": search_id, "classification": "PUBLIC"},
        )
        assert resp.status_code == 202

        with SessionLocal() as s:
            from database.models import AuditLog

            row = s.query(AuditLog).filter(AuditLog.action == "dossier.generation_requested").first()
            assert row is not None
            assert row.entity_type == "dossiers"
            assert row.actor == f"user:{user.id}"
            assert row.payload["search_id"] == search_id

    def test_rejects_invalid_classification(self, app_client) -> None:
        client, _SessionLocal, user, _ = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        resp = client.post(
            "/api/dossiers",
            json={"search_id": search_id, "classification": "TOP_SECRET"},
        )

        assert resp.status_code == 422
        assert "invalid_classification" in resp.json()["detail"]

    def test_rejects_unknown_search(self, app_client) -> None:
        client, *_ = app_client

        resp = client.post(
            "/api/dossiers",
            json={"search_id": 99999, "classification": "PUBLIC"},
        )

        assert resp.status_code == 404
        assert resp.json()["detail"] == "search_not_found"

    def test_blocks_non_creator_without_role(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client

        # Seed a search owned by someone else (created_by != current user).
        with SessionLocal() as s:
            other = User(
                name="Other",
                email="other@example.com",
                password_hash="placeholder",
                role="INVESTIGATOR",
                status="active",
            )
            s.add(other)
            s.flush()
            inquiry = Inquiry(code="INQ-DOS-2")
            s.add(inquiry)
            s.flush()
            their_search = Search(inquiry_id=inquiry.id, query="*", status="completed", created_by=other.id)
            s.add(their_search)
            s.commit()
            their_search_id = their_search.id

        resp = client.post(
            "/api/dossiers",
            json={"search_id": their_search_id, "classification": "PUBLIC"},
        )

        assert resp.status_code == 403
        assert resp.json()["detail"] == "insufficient_role"

    def test_rejects_when_dossier_already_exists(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        with SessionLocal() as s:
            existing = Dossier(
                search_id=search_id,
                generated_by=user.id,
                status="DRAFT",
                classification="PUBLIC",
                size_bytes=10,
                storage_path="s3://x.pdf",
                sha256="a" * 64,
            )
            s.add(existing)
            s.commit()

        resp = client.post(
            "/api/dossiers",
            json={"search_id": search_id, "classification": "PUBLIC"},
        )

        assert resp.status_code == 409
        assert "dossier_already_exists_for_search" in resp.json()["detail"]


@pytest.mark.unit
class TestGetDossierStatus:
    def test_pending_when_dossier_not_yet_created(self, app_client) -> None:
        client, _SessionLocal, user, _ = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        resp = client.get(f"/api/dossiers/{search_id}/status")

        assert resp.status_code == 200
        body = resp.json()
        assert body["search_id"] == search_id
        assert body["state"] == "pending"
        assert body["dossier_id"] is None

    def test_returns_persisted_state_after_creation(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        with SessionLocal() as s:
            dossier = Dossier(
                search_id=search_id,
                generated_by=user.id,
                status="DRAFT",
                classification="RESTRICTED",
                size_bytes=42,
                storage_path="s3://example.pdf",
                sha256="b" * 64,
            )
            s.add(dossier)
            s.commit()
            dossier_id = dossier.id

        resp = client.get(f"/api/dossiers/{search_id}/status")

        assert resp.status_code == 200
        body = resp.json()
        assert body["state"] == "draft"
        assert body["dossier_id"] == dossier_id
        assert body["classification"] == "RESTRICTED"
        assert body["sha256"] == "b" * 64

    def test_rejects_unknown_search(self, app_client) -> None:
        client, *_ = app_client

        resp = client.get("/api/dossiers/99999/status")

        assert resp.status_code == 404
