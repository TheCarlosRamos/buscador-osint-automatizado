"""Unit tests for the new ``/health/db`` and ``/health/redis`` endpoints (#16)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database.connection import Base
from src.auth.dependencies import get_db
from src.main import create_app

pytestmark = pytest.mark.unit


@pytest.fixture
def app_client() -> Iterator[TestClient]:
    """Build an app instance with the SQLite in-memory engine wired in.

    The default ``get_db`` would try to reach the configured Postgres URL;
    for the unit-test view of these endpoints we want a fixture-controlled
    Session so we can assert both happy + sad paths.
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
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db
    # Bare TestClient — no ``with`` block — avoids the FastAPI lifespan
    # which would try to construct a real KafkaEventPublisher (requires
    # confluent_kafka + a live broker). Same pattern as test_orchestration_router.
    client = TestClient(app)
    try:
        yield client
    finally:
        client.close()
        engine.dispose()


class TestHealthDb:
    def test_returns_ok_when_select_one_succeeds(self, app_client: TestClient) -> None:
        resp = app_client.get("/health/db")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

    def test_returns_503_on_sqlalchemy_error(self) -> None:
        # Inject a Session whose execute() raises OperationalError to
        # simulate a downed Postgres without standing one up.
        class _BrokenSession:
            def execute(self, *args, **kwargs):
                raise OperationalError("SELECT 1", {}, Exception("connection refused"))

            def close(self) -> None:
                pass

        def _override_broken() -> Iterator:
            yield _BrokenSession()

        app = create_app()
        app.dependency_overrides[get_db] = _override_broken
        # Bare TestClient(app) (no ``with`` block) avoids triggering the
        # FastAPI lifespan — same pattern as test_orchestration_router —
        # because the lifespan instantiates a real KafkaEventPublisher
        # which requires confluent_kafka and a reachable broker.
        client = TestClient(app)
        try:
            resp = client.get("/health/db")
        finally:
            client.close()
        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "error"
        # No driver-level details leak; only the exception class name.
        assert body["error"] == "OperationalError"


class TestHealthRedis:
    def test_returns_ok_when_ping_succeeds(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from src import main as main_module

        class _FakeClient:
            def ping(self) -> bool:
                return True

            def close(self) -> None:
                pass

        monkeypatch.setattr(main_module.redis_lib, "from_url", lambda *_a, **_kw: _FakeClient())

        app = create_app()
        client = TestClient(app)
        try:
            resp = client.get("/health/redis")
        finally:
            client.close()
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

    def test_returns_503_on_redis_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from src import main as main_module
        from src.main import redis_lib as imported_redis

        class _BrokenClient:
            def ping(self) -> bool:
                raise imported_redis.ConnectionError("nope")

            def close(self) -> None:
                pass

        monkeypatch.setattr(main_module.redis_lib, "from_url", lambda *_a, **_kw: _BrokenClient())

        app = create_app()
        client = TestClient(app)
        try:
            resp = client.get("/health/redis")
        finally:
            client.close()
        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "error"
        assert body["error"] == "ConnectionError"
