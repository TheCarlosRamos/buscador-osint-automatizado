"""Unit tests for the workers→backend internal endpoints (issues #23, #24)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database.connection import Base
from database.models import Source
from src.auth.dependencies import get_db
from src.main import create_app


@pytest.fixture
def app_client(monkeypatch) -> Iterator[tuple[TestClient, sessionmaker]]:
    monkeypatch.setenv("WORKER_API_KEY", "test-worker-key")
    monkeypatch.setenv("VAULT_ENABLED", "false")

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

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db

    with TestClient(app) as client:
        yield client, SessionLocal


@pytest.mark.unit
class TestAuthGate:
    def test_missing_header_returns_401(self, app_client):
        client, _ = app_client
        response = client.post("/api/internal/sources/stub", json={"type": "engine"})
        assert response.status_code == 401

    def test_wrong_key_returns_401(self, app_client):
        client, _ = app_client
        response = client.post(
            "/api/internal/sources/stub",
            json={"type": "engine"},
            headers={"X-Worker-Key": "guess"},
        )
        assert response.status_code == 401

    def test_correct_key_passes(self, app_client):
        client, _ = app_client
        response = client.post(
            "/api/internal/sources/stub",
            json={"type": "engine"},
            headers={"X-Worker-Key": "test-worker-key"},
        )
        assert response.status_code == 201


@pytest.mark.unit
class TestSourceUpsert:
    def test_creates_new_source(self, app_client):
        client, SessionLocal = app_client
        response = client.post(
            "/api/internal/sources/google",
            json={"type": "engine", "priority": 5},
            headers={"X-Worker-Key": "test-worker-key"},
        )
        assert response.status_code == 201
        body = response.json()
        assert body["name"] == "google"
        assert body["status"] == "created"

        session = SessionLocal()
        try:
            row = session.query(Source).filter_by(name="google").one()
            assert row.type == "engine"
            assert row.priority == 5
        finally:
            session.close()

    def test_idempotent_on_existing_source(self, app_client):
        client, _ = app_client
        first = client.post(
            "/api/internal/sources/google",
            json={"type": "engine"},
            headers={"X-Worker-Key": "test-worker-key"},
        )
        second = client.post(
            "/api/internal/sources/google",
            json={"type": "engine"},
            headers={"X-Worker-Key": "test-worker-key"},
        )
        assert first.status_code == 201
        assert second.status_code == 201  # router returns 201 by default; body indicates exists.
        assert second.json()["status"] == "exists"

    def test_rejects_invalid_type(self, app_client):
        client, _ = app_client
        response = client.post(
            "/api/internal/sources/google",
            json={"type": "spaceship"},
            headers={"X-Worker-Key": "test-worker-key"},
        )
        assert response.status_code == 400

    def test_persists_plugin_metadata_on_create(self, app_client):
        """Issue #197 — workers send the plugin's class metadata on
        boot so the orchestration fan-out can filter Source rows in
        pure SQL. Round-trip the four new fields end-to-end."""
        client, SessionLocal = app_client
        response = client.post(
            "/api/internal/sources/dodf",
            json={
                "type": "registry",
                "priority": 10,
                "supports": ["NAME", "CPF"],
                "requires_role": "SUPERVISOR",
                "needs_browser": True,
                "requires_residential_proxy": False,
            },
            headers={"X-Worker-Key": "test-worker-key"},
        )
        assert response.status_code == 201
        session = SessionLocal()
        try:
            row = session.query(Source).filter_by(name="dodf").one()
            assert row.supports == ["NAME", "CPF"]
            assert row.requires_role == "SUPERVISOR"
            assert row.needs_browser is True
            assert row.requires_residential_proxy is False
        finally:
            session.close()

    def test_refresh_metadata_on_existing_source(self, app_client):
        """A worker reboot with updated ``@scraper_plugin`` decorator
        values (e.g., a plugin that gained CPF support) must be able
        to ratchet the catalogued Source row, not be a no-op."""
        client, SessionLocal = app_client
        first = client.post(
            "/api/internal/sources/jusbrasil",
            json={"type": "registry", "supports": ["NAME"]},
            headers={"X-Worker-Key": "test-worker-key"},
        )
        assert first.status_code == 201
        second = client.post(
            "/api/internal/sources/jusbrasil",
            json={
                "type": "registry",
                "supports": ["NAME", "CPF"],
                "requires_role": "SUPERVISOR",
                "needs_browser": True,
            },
            headers={"X-Worker-Key": "test-worker-key"},
        )
        assert second.status_code == 201
        assert second.json()["status"] == "exists"
        session = SessionLocal()
        try:
            row = session.query(Source).filter_by(name="jusbrasil").one()
            assert row.supports == ["NAME", "CPF"]
            assert row.requires_role == "SUPERVISOR"
            assert row.needs_browser is True
        finally:
            session.close()

    def test_rejects_invalid_requires_role(self, app_client):
        client, _ = app_client
        response = client.post(
            "/api/internal/sources/google",
            json={"type": "engine", "requires_role": "GOD_MODE"},
            headers={"X-Worker-Key": "test-worker-key"},
        )
        assert response.status_code == 400


@pytest.mark.unit
class TestTelemetry:
    def _seed_source(self, session_factory):
        session = session_factory()
        try:
            source = Source(
                name="stub",
                type="engine",
                is_active=True,
                health_status="UNKNOWN",
                priority=0,
            )
            session.add(source)
            session.commit()
            return source.id
        finally:
            session.close()

    def test_updates_running_stats_on_success(self, app_client):
        client, SessionLocal = app_client
        self._seed_source(SessionLocal)

        response = client.post(
            "/api/internal/sources/stub/telemetry",
            json={"success": True, "latency_ms": 250},
            headers={"X-Worker-Key": "test-worker-key"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["total_attempts"] == 1
        assert body["success_rate"] == 1.0

    def test_updates_running_stats_on_failure(self, app_client):
        client, SessionLocal = app_client
        self._seed_source(SessionLocal)

        response = client.post(
            "/api/internal/sources/stub/telemetry",
            json={"success": False, "latency_ms": 9000, "failure_reason": "HTTP 503"},
            headers={"X-Worker-Key": "test-worker-key"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["total_attempts"] == 1
        assert body["success_rate"] == 0.0

    def test_404_for_unknown_source(self, app_client):
        client, _ = app_client
        response = client.post(
            "/api/internal/sources/missing/telemetry",
            json={"success": True, "latency_ms": 1},
            headers={"X-Worker-Key": "test-worker-key"},
        )
        assert response.status_code == 404
