"""Unit tests for :mod:`src.scrapers.router` (issues #179, #189)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database.connection import Base
from database.models import AuditLog, ScraperHealthHistory, Source, User
from src.auth.dependencies import get_current_user, get_db
from src.main import create_app


@pytest.fixture
def app_client() -> Iterator[tuple[TestClient, sessionmaker, dict[str, int]]]:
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
    investigator = User(
        name="Inv",
        email="inv@example.com",
        password_hash="x",
        role="INVESTIGATOR",
        status="active",
    )
    administrator = User(
        name="Admin",
        email="admin@example.com",
        password_hash="x",
        role="ADMINISTRATOR",
        status="active",
    )
    seed.add_all([investigator, administrator])
    seed.flush()

    now = datetime.now(UTC) - timedelta(minutes=5)
    cnpj = Source(
        name="cnpj-public-registry",
        type="public-registry",
        health_status="ACTIVE",
        success_rate=0.987,
        avg_latency_ms=412,
        total_attempts=900,
        total_successes=888,
        last_check_at=now,
    )
    social = Source(
        name="social-search-x",
        type="social",
        health_status="DEGRADED",
        success_rate=0.621,
        avg_latency_ms=2890,
        total_attempts=400,
        total_successes=248,
        last_check_at=now - timedelta(minutes=2),
        last_failure_reason="HTTP 429 from upstream — rate-limited",
    )
    legacy = Source(
        name="legacy-no-telemetry",
        type="public-registry",
        health_status="UNKNOWN",
        # Defaults: success_rate / avg_latency_ms are None until
        # the first scrape lands.
    )
    seed.add_all([cnpj, social, legacy])
    seed.flush()

    # Seed 25 history rows for ``cnpj-public-registry`` spanning ~2 hours of
    # samples (one every 5 min) so pagination tests can assert ordering and
    # paging without depending on Beat-task wiring. ``social-search-x`` gets
    # 3 rows so we can verify per-source isolation.
    cnpj_history = [
        ScraperHealthHistory(
            source_id=cnpj.id,
            sampled_at=now - timedelta(minutes=5 * i),
            health_status="ACTIVE" if i < 20 else "DEGRADED",
            success_rate=0.99 - (0.001 * i),
            avg_latency_ms=400 + (5 * i),
            last_failure_reason=None if i < 20 else "Slowdown detected",
        )
        for i in range(25)
    ]
    social_history = [
        ScraperHealthHistory(
            source_id=social.id,
            sampled_at=now - timedelta(minutes=5 * i),
            health_status="DEGRADED",
            success_rate=0.62,
            avg_latency_ms=2900,
            last_failure_reason="HTTP 429 from upstream — rate-limited",
        )
        for i in range(3)
    ]
    seed.add_all([*cnpj_history, *social_history])
    seed.commit()

    user_ids = {
        "investigator": investigator.id,
        "administrator": administrator.id,
    }
    seed.close()

    current_user_id = {"value": user_ids["investigator"]}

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
class TestListScraperHealth:
    def test_administrator_sees_every_source(self, app_client):
        client, _, _ = app_client
        client.set_current_user("administrator")

        response = client.get("/api/scrapers/health")
        assert response.status_code == 200
        items = response.json()["items"]
        assert len(items) == 3
        names = [item["name"] for item in items]
        assert names == sorted(names)

    def test_response_carries_telemetry_and_last_failure_reason(self, app_client):
        client, _, _ = app_client
        client.set_current_user("administrator")

        response = client.get("/api/scrapers/health")
        assert response.status_code == 200
        items = response.json()["items"]
        by_name = {item["name"]: item for item in items}

        active = by_name["cnpj-public-registry"]
        assert active["status"] == "ACTIVE"
        assert active["success_rate"] == pytest.approx(0.987, rel=1e-3)
        assert active["avg_latency_ms"] == 412
        # ACTIVE source: no current failure, column is NULL.
        assert active["last_failure_reason"] is None

        # DEGRADED source seeded with a failure reason — must surface verbatim
        # (issue #188).
        degraded = by_name["social-search-x"]
        assert degraded["status"] == "DEGRADED"
        assert degraded["last_failure_reason"] == "HTTP 429 from upstream — rate-limited"

        legacy = by_name["legacy-no-telemetry"]
        assert legacy["status"] == "UNKNOWN"
        assert legacy["success_rate"] is None
        assert legacy["avg_latency_ms"] is None
        assert legacy["last_failure_reason"] is None

    def test_proxy_required_flag_surfaces_per_source(self, app_client):
        # #400: the snapshot must carry ``proxy_required`` per source so the
        # dashboard can flag scrapers that silently return nothing when no
        # residential proxy is configured.
        client, SessionLocal, _ = app_client
        client.set_current_user("administrator")

        s = SessionLocal()
        try:
            s.add(
                Source(
                    name="linkedin",
                    type="social",
                    health_status="UNKNOWN",
                    requires_residential_proxy=True,
                )
            )
            s.commit()
        finally:
            s.close()

        response = client.get("/api/scrapers/health")
        assert response.status_code == 200
        by_name = {item["name"]: item for item in response.json()["items"]}

        # Proxy-dependent source flagged true.
        assert by_name["linkedin"]["proxy_required"] is True
        # Public-registry sources default to false.
        assert by_name["cnpj-public-registry"]["proxy_required"] is False

    def test_investigator_gets_403_and_writes_access_denied_audit_row(self, app_client):
        client, SessionLocal, _ = app_client
        client.set_current_user("investigator")

        response = client.get("/api/scrapers/health")
        assert response.status_code == 403
        assert response.json()["detail"] == "insufficient_role"

        s = SessionLocal()
        try:
            denied = s.query(AuditLog).filter(AuditLog.action == "scrapers.health.access_denied").all()
            assert len(denied) == 1
            payload = denied[0].payload
            assert payload["requester_role"] == "INVESTIGATOR"
            assert payload["endpoint"] == "GET /api/scrapers/health"
        finally:
            s.close()

    def test_writes_health_viewed_audit_row_on_success(self, app_client):
        client, SessionLocal, _ = app_client
        client.set_current_user("administrator")

        response = client.get("/api/scrapers/health")
        assert response.status_code == 200

        s = SessionLocal()
        try:
            rows = s.query(AuditLog).filter(AuditLog.action == "scrapers.health.viewed").all()
            assert len(rows) == 1
            assert rows[0].payload["count"] == 3
        finally:
            s.close()

    def test_history_false_keeps_snapshot_response_shape(self, app_client):
        # Regression guard: ``?history=false`` (or absent) must keep the
        # snapshot envelope — not a paginated one.
        client, _, _ = app_client
        client.set_current_user("administrator")

        response = client.get("/api/scrapers/health?history=false")
        assert response.status_code == 200
        body = response.json()
        assert "items" in body
        assert "total" not in body  # paginated envelope would carry this
        assert "page" not in body


@pytest.mark.unit
class TestScraperHealthHistory:
    def test_administrator_gets_paginated_latest_first(self, app_client):
        client, _, _ = app_client
        client.set_current_user("administrator")

        response = client.get(
            "/api/scrapers/health",
            params={"history": "true", "source": "cnpj-public-registry", "page": 1, "page_size": 10},
        )
        assert response.status_code == 200
        body = response.json()

        assert body["total"] == 25
        assert body["page"] == 1
        assert body["page_size"] == 10
        assert body["source"] == "cnpj-public-registry"

        items = body["items"]
        assert len(items) == 10
        # Latest first — ``sampled_at`` must be strictly non-increasing.
        timestamps = [item["sampled_at"] for item in items]
        assert timestamps == sorted(timestamps, reverse=True)

    def test_pagination_advances_to_second_page(self, app_client):
        client, _, _ = app_client
        client.set_current_user("administrator")

        page1 = client.get(
            "/api/scrapers/health",
            params={"history": "true", "source": "cnpj-public-registry", "page": 1, "page_size": 10},
        ).json()
        page2 = client.get(
            "/api/scrapers/health",
            params={"history": "true", "source": "cnpj-public-registry", "page": 2, "page_size": 10},
        ).json()

        assert page2["page"] == 2
        assert len(page2["items"]) == 10
        # No row leaks between pages.
        page1_stamps = {item["sampled_at"] for item in page1["items"]}
        page2_stamps = {item["sampled_at"] for item in page2["items"]}
        assert page1_stamps.isdisjoint(page2_stamps)

    def test_history_does_not_leak_other_sources(self, app_client):
        client, _, _ = app_client
        client.set_current_user("administrator")

        response = client.get(
            "/api/scrapers/health",
            params={"history": "true", "source": "social-search-x"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 3  # only the social-search-x rows
        assert body["source"] == "social-search-x"
        for item in body["items"]:
            assert item["status"] == "DEGRADED"

    def test_history_requires_source_param(self, app_client):
        client, _, _ = app_client
        client.set_current_user("administrator")

        response = client.get("/api/scrapers/health", params={"history": "true"})
        assert response.status_code == 400
        assert response.json()["detail"] == "source_required_for_history"

    def test_history_unknown_source_returns_404(self, app_client):
        client, _, _ = app_client
        client.set_current_user("administrator")

        response = client.get(
            "/api/scrapers/health",
            params={"history": "true", "source": "nonexistent-source"},
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "source_not_found"

    def test_investigator_history_gets_403_with_history_flag_in_audit(self, app_client):
        client, SessionLocal, _ = app_client
        client.set_current_user("investigator")

        response = client.get(
            "/api/scrapers/health",
            params={"history": "true", "source": "cnpj-public-registry"},
        )
        assert response.status_code == 403

        s = SessionLocal()
        try:
            denied = s.query(AuditLog).filter(AuditLog.action == "scrapers.health.access_denied").all()
            assert len(denied) == 1
            # The history-flag context is captured so a future analyst can
            # tell snapshot-probes from history-probes.
            assert denied[0].payload["history"] is True
        finally:
            s.close()

    def test_administrator_history_audit_row_records_source_and_page(self, app_client):
        client, SessionLocal, _ = app_client
        client.set_current_user("administrator")

        response = client.get(
            "/api/scrapers/health",
            params={"history": "true", "source": "cnpj-public-registry", "page": 2, "page_size": 5},
        )
        assert response.status_code == 200

        s = SessionLocal()
        try:
            rows = s.query(AuditLog).filter(AuditLog.action == "scrapers.health.history.viewed").all()
            assert len(rows) == 1
            payload = rows[0].payload
            assert payload["source"] == "cnpj-public-registry"
            assert payload["page"] == 2
            assert payload["page_size"] == 5
            assert payload["total"] == 25
        finally:
            s.close()

    def test_page_size_above_max_is_rejected(self, app_client):
        # FastAPI ``Query(le=200)`` enforces this — guard the contract.
        client, _, _ = app_client
        client.set_current_user("administrator")

        response = client.get(
            "/api/scrapers/health",
            params={"history": "true", "source": "cnpj-public-registry", "page_size": 201},
        )
        assert response.status_code == 422
