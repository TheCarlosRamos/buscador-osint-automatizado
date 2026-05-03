"""Unit tests for :mod:`src.events.router` (issue #18 §3).

Mounts :func:`create_app` against an in-memory SQLite DB and overrides
the auth + DB dependencies so the SSE / status endpoints can be
exercised without going through the full JWT flow. The Kafka consumer
in ``app.state`` is replaced with a tiny stub that returns whatever
queue the test pre-populated.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database.connection import Base
from database.models import AuditLog, Inquiry, Search, User
from src.auth.dependencies import get_current_user, get_db
from src.main import create_app


class _StubKafkaConsumer:
    """Minimal stand-in for the real Kafka consumer.

    Tests pre-populate ``self.queue`` with the events they want the SSE
    generator to see. ``subscribe`` always returns the same queue so
    tests don't have to thread it through.
    """

    def __init__(self) -> None:
        self.queue: asyncio.Queue = asyncio.Queue()
        self.subscribed: list[str] = []
        self.unsubscribed: list[tuple[str, asyncio.Queue]] = []

    def subscribe(self, search_id: str) -> asyncio.Queue:
        self.subscribed.append(search_id)
        return self.queue

    def unsubscribe(self, search_id: str, queue: asyncio.Queue) -> None:
        self.unsubscribed.append((search_id, queue))


@pytest.fixture
def app_client() -> Iterator[tuple[TestClient, sessionmaker, _StubKafkaConsumer, User]]:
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
    owner = User(
        name="Owner",
        email="owner@example.com",
        password_hash="placeholder",
        role="INVESTIGATOR",
        status="active",
    )
    seed.add(owner)
    seed.commit()
    seed.refresh(owner)
    owner_id = owner.id
    seed.close()

    def _override_current_user() -> User:
        s = SessionLocal()
        try:
            return s.get(User, owner_id)
        finally:
            s.close()

    stub_consumer = _StubKafkaConsumer()

    app = create_app()
    # TestClient doesn't trigger the FastAPI lifespan unless used as a
    # context manager, so the stub goes directly on app.state. Routes
    # read from there at request time.
    app.state.kafka_consumer = stub_consumer

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_current_user

    client = TestClient(app)
    try:
        # Re-fetch the owner via the override path so test code holds a
        # session-bound copy when it needs one.
        with SessionLocal() as s:
            owner_attached = s.get(User, owner_id)
            assert owner_attached is not None
            yield client, SessionLocal, stub_consumer, owner_attached
    finally:
        client.close()
        engine.dispose()


def _seed_search(session_factory: sessionmaker, *, created_by: int | None) -> int:
    s = session_factory()
    try:
        inquiry = Inquiry(code="INQ-EV-1")
        s.add(inquiry)
        s.flush()
        search = Search(
            inquiry_id=inquiry.id,
            query="test",
            status="running",
            created_by=created_by,
        )
        s.add(search)
        s.commit()
        return search.id
    finally:
        s.close()


def _seed_audit(session_factory: sessionmaker, *, search_id: int, action: str) -> None:
    s = session_factory()
    try:
        s.add(
            AuditLog(
                search_id=search_id,
                actor="system:test",
                action=action,
                entity_type="searches",
                entity_id=str(search_id),
                payload={"foo": "bar"},
                created_at=datetime.now(UTC),
            )
        )
        s.commit()
    finally:
        s.close()


@pytest.mark.unit
class TestSearchStatusFallback:
    def test_returns_200_with_status_and_audit_trail(self, app_client):
        client, SessionLocal, _, owner = app_client
        search_id = _seed_search(SessionLocal, created_by=owner.id)
        _seed_audit(SessionLocal, search_id=search_id, action="search.create")
        _seed_audit(SessionLocal, search_id=search_id, action="search.orchestrate.dispatch")

        response = client.get(f"/api/searches/{search_id}/status")
        assert response.status_code == 200
        body = response.json()
        assert body["search_id"] == search_id
        assert body["status"] == "running"
        # Newest first — both actions present.
        actions = [row["action"] for row in body["audit_trail"]]
        assert "search.orchestrate.dispatch" in actions
        assert "search.create" in actions

    def test_returns_404_for_unknown_search(self, app_client):
        client, _, _, _ = app_client
        response = client.get("/api/searches/9999/status")
        assert response.status_code == 404

    def test_returns_403_when_not_owner_and_not_supervisor(self, app_client):
        client, SessionLocal, _, _ = app_client
        # Search owned by a *different* user (id=9999, doesn't exist as a
        # real user — we just need created_by to not match the override).
        search_id = _seed_search(SessionLocal, created_by=9999)
        response = client.get(f"/api/searches/{search_id}/status")
        assert response.status_code == 403

    def test_supervisor_can_read_any_search(self, app_client):
        from src.auth.dependencies import get_current_user as gcu

        client, SessionLocal, _, _ = app_client

        # Promote the override to a SUPERVISOR.
        s = SessionLocal()
        try:
            supervisor = User(
                name="Boss",
                email="boss@example.com",
                password_hash="placeholder",
                role="SUPERVISOR",
                status="active",
            )
            s.add(supervisor)
            s.commit()
            supervisor_id = supervisor.id
        finally:
            s.close()

        def _supervisor_override() -> User:
            s2 = SessionLocal()
            try:
                return s2.get(User, supervisor_id)
            finally:
                s2.close()

        client.app.dependency_overrides[gcu] = _supervisor_override
        try:
            search_id = _seed_search(SessionLocal, created_by=9999)
            response = client.get(f"/api/searches/{search_id}/status")
            assert response.status_code == 200
        finally:
            client.app.dependency_overrides.pop(gcu, None)

    def test_returns_401_without_authentication(self, app_client):
        from src.auth.dependencies import get_current_user as gcu

        client, _, _, _ = app_client
        client.app.dependency_overrides.pop(gcu, None)
        response = client.get("/api/searches/1/status")
        assert response.status_code == 401


@pytest.mark.unit
class TestSseStream:
    """RBAC + plumbing tests for the SSE endpoint.

    The actual byte-level streaming is exercised by ``sse-starlette``'s
    own test suite and our manual smoke (``curl -N``); reproducing it
    inside ``TestClient`` reliably is awkward because the streaming
    generator's heartbeat keeps the connection open and the in-memory
    ASGI transport doesn't propagate disconnect cleanly.
    """

    def test_returns_403_when_not_owner(self, app_client):
        client, SessionLocal, _, _ = app_client
        search_id = _seed_search(SessionLocal, created_by=9999)
        response = client.get(f"/api/events/stream?search_id={search_id}")
        assert response.status_code == 403

    def test_returns_404_for_unknown_search(self, app_client):
        client, _, _, _ = app_client
        response = client.get("/api/events/stream?search_id=9999")
        assert response.status_code == 404

    def test_returns_503_when_consumer_unavailable(self, app_client):
        client, SessionLocal, _, owner = app_client
        # Drop the consumer from app.state — simulates a fresh process
        # whose lifespan hasn't run yet, or a degraded broker.
        client.app.state.kafka_consumer = None
        try:
            search_id = _seed_search(SessionLocal, created_by=owner.id)
            response = client.get(f"/api/events/stream?search_id={search_id}")
            assert response.status_code == 503
        finally:
            # Restore for any other test sharing the fixture instance.
            from tests.unit.test_events_router import _StubKafkaConsumer

            client.app.state.kafka_consumer = _StubKafkaConsumer()

    def test_returns_401_without_authentication(self, app_client):
        from src.auth.dependencies import get_current_user as gcu

        client, _, _, _ = app_client
        client.app.dependency_overrides.pop(gcu, None)
        response = client.get("/api/events/stream?search_id=1")
        assert response.status_code == 401


@pytest.mark.unit
class TestSseGeneratorDirect:
    """Exercises the underlying generator without going through
    ``TestClient.stream`` — gives us a deterministic way to assert the
    encoding contract that frontends depend on."""

    def test_generator_yields_payload_with_event_type_and_json_data(self, app_client, monkeypatch: pytest.MonkeyPatch):
        from src.events.router import stream_events

        client, SessionLocal, stub_consumer, owner = app_client
        search_id = _seed_search(SessionLocal, created_by=owner.id)

        # Drive the SSE generator without an HTTP layer: build a fake
        # Request that reports a permanent disconnect after one yield, so
        # the generator exits cleanly instead of looping on the heartbeat.
        class _FakeRequest:
            app = client.app
            _disconnect_calls = 0

            async def is_disconnected(self) -> bool:
                # First call: stay connected so the generator pulls an
                # event. Subsequent calls: report disconnect to stop.
                self._disconnect_calls += 1
                return self._disconnect_calls > 1

        stub_consumer.queue.put_nowait(
            {
                "event_type": "DOSSIER_GENERATION_STARTED",
                "search_id": str(search_id),
                "dossier_id": "1",
                "user_id": str(owner.id),
                "details": {"stage": "kickoff"},
            }
        )

        # Resolve the per-test owner via the same SessionLocal
        s = SessionLocal()
        try:
            owner_in_session = s.get(type(owner), owner.id)
        finally:
            s.close()

        # Call the route handler directly. The DB dependency is provided
        # via a fresh session because we're outside FastAPI's DI.
        db = SessionLocal()
        try:
            response = asyncio.run(
                stream_events(
                    request=_FakeRequest(),  # type: ignore[arg-type]
                    search_id=search_id,
                    db=db,
                    user=owner_in_session,
                )
            )
        finally:
            db.close()

        # ``stream_events`` returns an EventSourceResponse — drain its
        # body_iterator. Our generator yields dicts shaped as
        # ``{"event": <type>, "data": <json string>}``; sse-starlette
        # later turns those into the wire bytes ``event: ...\ndata: ...``.
        async def _drain() -> list[dict[str, str]]:
            yielded: list[dict[str, str]] = []
            async for item in response.body_iterator:
                yielded.append(item)
                if any(d.get("event") == "DOSSIER_GENERATION_STARTED" for d in yielded):
                    break
            return yielded

        items = asyncio.run(_drain())
        # Find the dossier-started frame the generator yielded.
        match = next(
            (item for item in items if item.get("event") == "DOSSIER_GENERATION_STARTED"),
            None,
        )
        assert match is not None, items
        parsed = json.loads(match["data"])
        assert parsed["event_type"] == "DOSSIER_GENERATION_STARTED"
        assert parsed["details"] == {"stage": "kickoff"}
        # Subscription was registered AND released — finally block fires.
        assert str(search_id) in stub_consumer.subscribed
        assert any(call[0] == str(search_id) for call in stub_consumer.unsubscribed)
