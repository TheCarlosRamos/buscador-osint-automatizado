"""Unit tests for the dossier HTTP layer (issues #88, #65).

Mirrors :mod:`tests.unit.test_orchestration_router`: a real ``create_app``
with ``dependency_overrides`` for ``get_db``, ``get_current_user``, and the
dossier dispatcher so the tests can assert that the worker was called
without standing up Celery.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database.connection import Base
from database.models import (
    AuditLog,
    CollectionResult,
    Dossier,
    Evidence,
    EvidencePerson,
    Inquiry,
    Person,
    Search,
    SearchCriterion,
    Source,
    Team,
    User,
)
from src.auth.dependencies import get_current_user, get_db
from src.dossier.router import get_dossier_dispatcher, get_dossier_revision_dispatcher
from src.main import create_app


class _NoopPublisher:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def publish_json(self, topic: str, payload: dict, key: str | None = None) -> None:
        self.calls.append({"topic": topic, "payload": payload, "key": key})

    def health_check(self) -> dict:
        return {"status": "ok"}


class _NoopConsumer:
    def start(self, _loop) -> None:
        pass

    def stop(self) -> None:
        pass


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

    app = create_app(kafka_publisher=_NoopPublisher(), kafka_consumer=_NoopConsumer())
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_current_user
    app.dependency_overrides[get_dossier_dispatcher] = _recording_dispatcher
    app.dependency_overrides[get_dossier_revision_dispatcher] = _recording_dispatcher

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
        assert "latest_dossier_already_exists_for_search" in resp.json()["detail"]


@pytest.mark.unit
class TestReviseDossiers:
    def test_returns_202_and_dispatches_new_dossier_id(self, app_client) -> None:
        client, SessionLocal, user, dispatch_calls = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        with SessionLocal() as s:
            current = Dossier(
                search_id=search_id,
                generated_by=user.id,
                status="FINAL",
                classification="PUBLIC",
                size_bytes=10,
                storage_path="s3://old.pdf",
                sha256="a" * 64,
            )
            evidence = Evidence(
                search_id=search_id,
                source="receita",
                source_url="https://example.test/receita",
                storage_path="buscas/1/evidence",
                sha256="b" * 64,
                content_type="application/pdf",
                read_only=True,
            )
            result = CollectionResult(
                search_id=search_id,
                source_id=None,
                status="success",
                content_hash="c" * 64,
                collected_at=datetime.now(UTC),
            )
            s.add_all([current, evidence, result])
            s.commit()
            current_id = current.id
            evidence_id = evidence.id
            result_id = result.id

        resp = client.post(
            f"/api/searches/{search_id}/dossiers/{current_id}/revise",
            json={
                "justification": "Remocao de falsos positivos",
                "excluded_evidence_ids": [evidence_id],
                "excluded_result_ids": [result_id],
            },
        )

        assert resp.status_code == 202
        body = resp.json()
        assert body["search_id"] == search_id
        assert body["revised_from_dossier_id"] == current_id
        assert body["status_url"] == f"/api/dossiers/{search_id}/status"
        assert body["stream_url"] == f"/api/events/stream?search_id={search_id}"
        assert dispatch_calls == [(body["dossier_id"],)]

        with SessionLocal() as s:
            old_row = s.get(Dossier, current_id)
            new_row = s.get(Dossier, body["dossier_id"])
            assert old_row is not None
            assert new_row is not None
            assert old_row.status == "SUPERSEDED"
            assert old_row.is_latest_version is False
            assert new_row.parent_dossier_id == current_id
            assert new_row.status == "DRAFT"
            assert new_row.is_latest_version is True
            assert new_row.revision_metadata["excluded_evidence_ids"] == [evidence_id]
            assert new_row.revision_metadata["excluded_result_ids"] == [result_id]

            audit = s.query(AuditLog).filter(AuditLog.action == "dossier.revised").one()
            assert audit.payload["old_dossier_id"] == current_id
            assert audit.payload["new_dossier_id"] == new_row.id
            assert audit.payload["justification"] == "Remocao de falsos positivos"

    def test_rejects_non_final_or_non_latest_target(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        with SessionLocal() as s:
            current = Dossier(
                search_id=search_id,
                generated_by=user.id,
                status="DRAFT",
                classification="PUBLIC",
                size_bytes=10,
                storage_path="s3://draft.pdf",
                sha256="a" * 64,
            )
            s.add(current)
            s.commit()
            current_id = current.id

        resp = client.post(
            f"/api/searches/{search_id}/dossiers/{current_id}/revise",
            json={"justification": "Estado invalido"},
        )

        assert resp.status_code == 409
        assert "must be FINAL and latest" in resp.json()["detail"]

    def test_rejects_exclusion_ids_from_other_search(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        with SessionLocal() as s:
            current = Dossier(
                search_id=search_id,
                generated_by=user.id,
                status="FINAL",
                classification="PUBLIC",
                size_bytes=10,
                storage_path="s3://old.pdf",
                sha256="a" * 64,
            )
            other_inquiry = Inquiry(code="INQ-OTHER-REV")
            s.add(other_inquiry)
            s.flush()
            other_search = Search(inquiry_id=other_inquiry.id, query="*", status="completed", created_by=user.id)
            s.add(other_search)
            s.flush()
            foreign_evidence = Evidence(
                search_id=other_search.id,
                source="outra",
                source_url="https://example.test/outra",
                storage_path="buscas/outra/evidence",
                sha256="d" * 64,
                content_type="application/pdf",
                read_only=True,
            )
            s.add_all([current, foreign_evidence])
            s.commit()
            current_id = current.id
            foreign_evidence_id = foreign_evidence.id

        resp = client.post(
            f"/api/searches/{search_id}/dossiers/{current_id}/revise",
            json={
                "justification": "Id invalido",
                "excluded_evidence_ids": [foreign_evidence_id],
            },
        )

        assert resp.status_code == 400
        assert "invalid_revision_targets:excluded_evidence_ids" in resp.json()["detail"]

    def test_returns_404_when_dossier_does_not_belong_to_search(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        with SessionLocal() as s:
            inquiry = Inquiry(code="INQ-MISMATCH-REV")
            s.add(inquiry)
            s.flush()
            other_search = Search(inquiry_id=inquiry.id, query="*", status="completed", created_by=user.id)
            s.add(other_search)
            s.flush()
            foreign = Dossier(
                search_id=other_search.id,
                generated_by=user.id,
                status="FINAL",
                classification="PUBLIC",
                size_bytes=10,
                storage_path="s3://foreign.pdf",
                sha256="e" * 64,
            )
            s.add(foreign)
            s.commit()
            foreign_id = foreign.id

        resp = client.post(
            f"/api/searches/{search_id}/dossiers/{foreign_id}/revise",
            json={"justification": "Nao pertence"},
        )

        assert resp.status_code == 404
        assert resp.json()["detail"] == "dossier_not_found"


@pytest.mark.unit
class TestListDossierVersions:
    def test_returns_404_when_search_does_not_exist(self, app_client) -> None:
        client, *_ = app_client

        resp = client.get("/api/searches/99999/dossiers")

        assert resp.status_code == 404
        assert resp.json()["detail"] == "search_not_found"

    def test_returns_403_when_user_cannot_view_search(self, app_client) -> None:
        client, SessionLocal, _user, _ = app_client

        with SessionLocal() as s:
            other = User(
                name="Other Owner",
                email="other-owner@example.com",
                password_hash="placeholder",
                role="INVESTIGATOR",
                status="active",
            )
            s.add(other)
            s.flush()
            inquiry = Inquiry(code="INQ-VERSIONS-FORBIDDEN")
            s.add(inquiry)
            s.flush()
            search = Search(inquiry_id=inquiry.id, query="*", status="completed", created_by=other.id)
            s.add(search)
            s.commit()
            search_id = search.id

        resp = client.get(f"/api/searches/{search_id}/dossiers")

        assert resp.status_code == 403
        assert resp.json()["detail"] == "insufficient_role"

    def test_returns_empty_list_when_search_has_no_dossiers(self, app_client) -> None:
        client, _SessionLocal, user, _ = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        resp = client.get(f"/api/searches/{search_id}/dossiers")

        assert resp.status_code == 200
        assert resp.json() == {"items": []}

    def test_returns_multiple_versions_newest_first(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        with SessionLocal() as s:
            v1 = Dossier(
                search_id=search_id,
                generated_by=user.id,
                status="SUPERSEDED",
                classification="PUBLIC",
                version_number=1,
                is_latest_version=False,
                size_bytes=10,
                storage_path="s3://v1.pdf",
                sha256="1" * 64,
            )
            s.add(v1)
            s.flush()
            v2 = Dossier(
                search_id=search_id,
                generated_by=user.id,
                parent_dossier_id=v1.id,
                status="FINAL",
                classification="PUBLIC",
                version_number=2,
                is_latest_version=True,
                revision_metadata={"justification": "Recorte revisado"},
                size_bytes=20,
                storage_path="s3://v2.pdf",
                sha256="2" * 64,
            )
            s.add(v2)
            s.commit()
            v1_id = v1.id
            v2_id = v2.id

        resp = client.get(f"/api/searches/{search_id}/dossiers")

        assert resp.status_code == 200
        items = resp.json()["items"]
        assert [item["id"] for item in items] == [v2_id, v1_id]
        assert [item["version_number"] for item in items] == [2, 1]
        assert items[0]["status"] == "completed"
        assert items[0]["is_latest_version"] is True
        assert items[0]["parent_dossier_id"] == v1_id
        assert items[0]["revision_metadata"]["justification"] == "Recorte revisado"
        assert items[1]["status"] == "completed"
        assert items[1]["is_latest_version"] is False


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

    def test_prefers_latest_version_when_search_has_history(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        search_id = user._test_search_id  # type: ignore[attr-defined]

        with SessionLocal() as s:
            old = Dossier(
                search_id=search_id,
                generated_by=user.id,
                status="SUPERSEDED",
                classification="PUBLIC",
                is_latest_version=False,
                size_bytes=10,
                storage_path="s3://old.pdf",
                sha256="c" * 64,
            )
            s.add(old)
            s.flush()
            new = Dossier(
                search_id=search_id,
                generated_by=user.id,
                parent_dossier_id=old.id,
                status="DRAFT",
                classification="PUBLIC",
                size_bytes=0,
                storage_path="",
                sha256="",
            )
            s.add(new)
            s.commit()
            new_id = new.id

        resp = client.get(f"/api/dossiers/{search_id}/status")

        assert resp.status_code == 200
        body = resp.json()
        assert body["dossier_id"] == new_id
        assert body["state"] == "draft"

    def test_rejects_unknown_search(self, app_client) -> None:
        client, *_ = app_client

        resp = client.get("/api/dossiers/99999/status")

        assert resp.status_code == 404


def _seed_dossier(
    SessionLocal: sessionmaker,  # noqa: N803  # mirrors fixture name
    *,
    inquiry_code: str,
    agent_name: str,
    agent_role: str = "INVESTIGATOR",
    agent_team_id: int | None = None,
    classification: str = "PUBLIC",
    backend_status: str = "FINAL",
    criteria_values: list[str] | None = None,
    created_at: datetime | None = None,
) -> tuple[int, int, int]:
    """Helper: insert a self-contained Dossier (+ Inquiry + Search + User).

    Returns ``(dossier_id, search_id, agent_id)``.
    """
    s = SessionLocal()
    try:
        agent = User(
            name=agent_name,
            email=f"{agent_name.replace(' ', '_').lower()}-{inquiry_code}@example.com",
            password_hash="placeholder",
            role=agent_role,
            status="active",
            team_id=agent_team_id,
        )
        s.add(agent)
        s.flush()
        inquiry = Inquiry(code=inquiry_code)
        s.add(inquiry)
        s.flush()
        search = Search(inquiry_id=inquiry.id, query="*", status="completed", created_by=agent.id)
        s.add(search)
        s.flush()
        for value in criteria_values or []:
            s.add(SearchCriterion(search_id=search.id, criterion_type="cpf", criterion_value=value))
        dossier = Dossier(
            search_id=search.id,
            generated_by=agent.id,
            status=backend_status,
            classification=classification,
            size_bytes=128,
            storage_path=f"buscas/{search.id}/dossier/{inquiry_code}.pdf",
            sha256="a" * 64,
        )
        if created_at is not None:
            dossier.created_at = created_at
        s.add(dossier)
        s.commit()
        return dossier.id, search.id, agent.id
    finally:
        s.close()


@pytest.mark.unit
class TestListDossiers:
    def test_empty_when_no_dossiers(self, app_client) -> None:
        client, *_ = app_client
        resp = client.get("/api/dossiers")
        assert resp.status_code == 200
        body = resp.json()
        assert body == {"items": [], "total": 0, "page": 1, "page_size": 20}

    def test_investigator_sees_only_own_dossiers(self, app_client) -> None:
        # Default fixture user is INVESTIGATOR (id=creator_id). Seed two
        # dossiers: one for the current user, one for someone else. The
        # other-user one must NOT appear in the list.
        client, SessionLocal, user, _ = app_client

        # Mine — generated_by == user.id requires the helper to wire up
        # a fresh inquiry/search and assign Dossier.generated_by manually.
        with SessionLocal() as s:
            inq = Inquiry(code="INQ-MINE")
            s.add(inq)
            s.flush()
            sr = Search(inquiry_id=inq.id, query="*", status="completed", created_by=user.id)
            s.add(sr)
            s.flush()
            mine = Dossier(
                search_id=sr.id,
                generated_by=user.id,
                status="FINAL",
                classification="PUBLIC",
                size_bytes=10,
                storage_path="s3://mine.pdf",
                sha256="m" * 64,
            )
            s.add(mine)
            s.commit()

        _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-OTHER",
            agent_name="Other Agent",
        )

        resp = client.get("/api/dossiers")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert len(body["items"]) == 1
        assert body["items"][0]["inquiry_number"] == "INQ-MINE"

    def test_administrator_sees_all_dossiers(self, app_client) -> None:
        # Promote the fixture user to ADMINISTRATOR mid-test, seed two
        # dossiers from different agents, expect both in the list.
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        _seed_dossier(SessionLocal, inquiry_code="INQ-A", agent_name="Agent A")
        _seed_dossier(SessionLocal, inquiry_code="INQ-B", agent_name="Agent B")

        resp = client.get("/api/dossiers")
        assert resp.status_code == 200
        assert resp.json()["total"] == 2

    def test_supervisor_sees_only_same_team_dossiers(self, app_client) -> None:
        # SUPERVISOR scope is the requester's team (#163). Seed Team A
        # and Team B; promote the fixture user to SUPERVISOR on Team A;
        # expect Team A's dossier visible and Team B's hidden.
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            team_a = Team(name="Team A")
            team_b = Team(name="Team B")
            s.add_all([team_a, team_b])
            s.flush()
            team_a_id, team_b_id = team_a.id, team_b.id
            attached = s.get(User, user.id)
            attached.role = "SUPERVISOR"
            attached.team_id = team_a_id
            s.commit()

        _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-TEAM-A",
            agent_name="Alice TeamA",
            agent_team_id=team_a_id,
        )
        _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-TEAM-B",
            agent_name="Bob TeamB",
            agent_team_id=team_b_id,
        )

        resp = client.get("/api/dossiers")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["items"][0]["inquiry_number"] == "INQ-TEAM-A"

    def test_supervisor_with_no_team_sees_only_own_dossiers(self, app_client) -> None:
        # SUPERVISOR + team_id=None defensively falls back to own-only:
        # they see their own work but never another agent's row (#163
        # acceptance).
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "SUPERVISOR"
            attached.team_id = None
            s.commit()

        # Own dossier (visible).
        with SessionLocal() as s:
            inq = Inquiry(code="INQ-OWN-NOTEAM")
            s.add(inq)
            s.flush()
            sr = Search(inquiry_id=inq.id, query="*", status="completed", created_by=user.id)
            s.add(sr)
            s.flush()
            s.add(
                Dossier(
                    search_id=sr.id,
                    generated_by=user.id,
                    status="FINAL",
                    classification="PUBLIC",
                    size_bytes=10,
                    storage_path="s3://own.pdf",
                    sha256="o" * 64,
                )
            )
            s.commit()

        # Someone else's dossier (must be hidden).
        _seed_dossier(SessionLocal, inquiry_code="INQ-OTHER-NOTEAM", agent_name="Stranger")

        resp = client.get("/api/dossiers")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert body["items"][0]["inquiry_number"] == "INQ-OWN-NOTEAM"

    def test_pagination(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        for i in range(5):
            _seed_dossier(SessionLocal, inquiry_code=f"INQ-{i:03d}", agent_name=f"A{i}")

        resp = client.get("/api/dossiers?page=1&page_size=2")
        body = resp.json()
        assert resp.status_code == 200
        assert body["total"] == 5
        assert len(body["items"]) == 2
        assert body["page"] == 1
        assert body["page_size"] == 2

        resp2 = client.get("/api/dossiers?page=3&page_size=2")
        assert resp2.status_code == 200
        assert resp2.json()["total"] == 5
        assert len(resp2.json()["items"]) == 1  # 5 % 2 == 1 on the last page

    def test_status_filter(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        _seed_dossier(SessionLocal, inquiry_code="INQ-FIN", agent_name="A1", backend_status="FINAL")
        _seed_dossier(SessionLocal, inquiry_code="INQ-DRAFT", agent_name="A2", backend_status="DRAFT")
        _seed_dossier(SessionLocal, inquiry_code="INQ-REV", agent_name="A3", backend_status="REVOKED")

        resp = client.get("/api/dossiers?status=completed")
        assert resp.status_code == 200
        items = resp.json()["items"]
        assert len(items) == 1
        assert items[0]["inquiry_number"] == "INQ-FIN"
        assert items[0]["status"] == "completed"

        # in_progress maps to backend DRAFT.
        resp2 = client.get("/api/dossiers?status=in_progress")
        assert [i["inquiry_number"] for i in resp2.json()["items"]] == ["INQ-DRAFT"]

        # failed maps to backend REVOKED.
        resp3 = client.get("/api/dossiers?status=failed")
        assert [i["inquiry_number"] for i in resp3.json()["items"]] == ["INQ-REV"]

    def test_inquiry_number_filter_partial_match(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        _seed_dossier(SessionLocal, inquiry_code="INQ-2026-001", agent_name="A1")
        _seed_dossier(SessionLocal, inquiry_code="INQ-2025-999", agent_name="A2")

        resp = client.get("/api/dossiers?inquiry_number=2026")
        assert [i["inquiry_number"] for i in resp.json()["items"]] == ["INQ-2026-001"]

    def test_search_terms_matches_criterion_value(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-MATCH",
            agent_name="A1",
            criteria_values=["12345678901"],
        )
        _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-NOMATCH",
            agent_name="A2",
            criteria_values=["00000000000"],
        )

        resp = client.get("/api/dossiers?search_terms=12345")
        assert [i["inquiry_number"] for i in resp.json()["items"]] == ["INQ-MATCH"]

    def test_sort_direction_asc_returns_oldest_first(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        old = datetime.now(UTC) - timedelta(days=10)
        new = datetime.now(UTC)
        _seed_dossier(SessionLocal, inquiry_code="INQ-OLD", agent_name="A1", created_at=old)
        _seed_dossier(SessionLocal, inquiry_code="INQ-NEW", agent_name="A2", created_at=new)

        resp = client.get("/api/dossiers?sort_direction=asc")
        codes = [i["inquiry_number"] for i in resp.json()["items"]]
        assert codes == ["INQ-OLD", "INQ-NEW"]

    def test_invalid_status_filter_rejected_with_422(self, app_client) -> None:
        client, *_ = app_client
        resp = client.get("/api/dossiers?status=bogus")
        assert resp.status_code == 422
        assert "invalid_status" in resp.json()["detail"]


@pytest.mark.unit
class TestGetDossierDetail:
    def test_returns_full_detail_envelope(self, app_client) -> None:
        # Promote to SUPERVISOR so the detail RBAC passes for a dossier
        # owned by someone else (covers the "supervisor sees all" path).
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        dossier_id, search_id, _ = _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-DET-1",
            agent_name="Alice Investigator",
            classification="RESTRICTED",
            backend_status="FINAL",
            criteria_values=["12345678901", "alice@example.com"],
        )

        # Seed an Evidence row + Source + CollectionResult so the
        # ``evidence_items`` and ``sources`` arrays surface real data.
        with SessionLocal() as s:
            ev = Evidence(
                search_id=search_id,
                source="DODF",
                source_url="https://dodf.example/1",
                storage_path="x",
                sha256="e" * 64,
                content_type="application/pdf",
                read_only=True,
            )
            s.add(ev)
            src = Source(name="Receita Federal", type="api", priority=1, health_status="ACTIVE")
            s.add(src)
            s.flush()
            s.add(
                CollectionResult(
                    search_id=search_id,
                    source_id=src.id,
                    status="consolidated",
                    raw_data={},
                    size_bytes=10,
                    content_hash="h" * 64,
                    attempts=1,
                    collected_at=datetime.now(UTC),
                )
            )
            s.commit()

        resp = client.get(f"/api/dossiers/{dossier_id}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == dossier_id
        assert body["search_id"] == search_id
        assert body["inquiry_number"] == "INQ-DET-1"
        assert set(body["search_terms"]) == {"12345678901", "alice@example.com"}
        assert body["status"] == "completed"  # FINAL → completed
        assert body["classification"] == "RESTRICTED"
        assert body["created_by_agent_name"] == "Alice Investigator"
        assert len(body["evidence_items"]) == 1
        assert body["evidence_items"][0]["sha256"] == "e" * 64
        assert body["evidence_items"][0]["title"] == "DODF"
        # Issue #232 — per-evidence person attribution. Empty by default
        # (this dossier seeded no persons + no join rows).
        assert body["evidence_items"][0]["person_ids"] == []
        assert len(body["sources"]) == 1
        assert body["sources"][0]["name"] == "Receita Federal"
        assert body["sources"][0]["status"] == "consolidated"
        # Issue #220 — persons array always present, empty by default.
        assert body["persons"] == []

    def test_detail_surfaces_persons_with_confidence(self, app_client) -> None:
        """Issue #220 — ``GET /api/dossiers/{id}`` mirrors the search-results
        endpoint's ``persons`` array (#56) so the dossier-detail page can
        render the same confidence-graded entity list via
        ``PersonResultsList``. The helper
        :func:`list_persons_for_search_results` is the single source of
        truth — this test asserts the wire-level shape and the
        confidence-desc ordering it enforces."""
        from decimal import Decimal

        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        dossier_id, search_id, _ = _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-DET-PERSONS",
            agent_name="Alice Investigator",
            classification="RESTRICTED",
            backend_status="FINAL",
        )

        with SessionLocal() as s:
            # Insert in non-monotonic order so the test actually proves
            # the ORDER BY rather than the insertion order coinciding
            # with desc.
            s.add_all(
                [
                    Person(
                        search_id=search_id,
                        full_name_normalized="Maria Souza",
                        name_dedup_key="maria-souza",
                        confidence_score=Decimal("0.620"),
                        emails=["maria@example.com"],
                    ),
                    Person(
                        search_id=search_id,
                        full_name_normalized="Joao Silva",
                        name_dedup_key="joao-silva",
                        confidence_score=Decimal("0.940"),
                        emails=["joao@example.com"],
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

        resp = client.get(f"/api/dossiers/{dossier_id}")
        assert resp.status_code == 200
        persons = resp.json()["persons"]
        assert len(persons) == 3
        scores = [p["confidence_score"] for p in persons]
        assert scores == sorted(scores, reverse=True)
        assert all(isinstance(s, float) for s in scores)
        # Top row carries the fields the frontend's ``PersonResult``
        # consumes — full name, emails, and a ``sources`` list (always
        # present, populated by the helper once #221 lands).
        top = persons[0]
        assert top["full_name_normalized"] == "Joao Silva"
        assert top["emails"] == ["joao@example.com"]
        assert "sources" in top
        assert isinstance(top["sources"], list)

    def test_detail_surfaces_per_evidence_person_attribution(self, app_client) -> None:
        """Issue #232 — ``GET /api/dossiers/{id}`` exposes the M:N
        ``evidence_persons`` linkage as ``person_ids`` per evidence
        item. A future renderer (PDF #17 / frontend grouping) walks
        this list to attribute one evidence to multiple persons —
        especially useful for multi-person scrapes (a corporate
        registry naming a company + several directors)."""
        from database.models import EvidencePerson

        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        dossier_id, search_id, _ = _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-DET-EV-PERSONS",
            agent_name="Alice Investigator",
            classification="RESTRICTED",
            backend_status="FINAL",
        )

        with SessionLocal() as s:
            ev = Evidence(
                search_id=search_id,
                source="DODF",
                source_url="https://dodf.example/2",
                storage_path="x",
                sha256="b" * 64,
                content_type="application/pdf",
                read_only=True,
            )
            s.add(ev)
            persons = [
                Person(
                    search_id=search_id,
                    full_name_normalized="Joao Silva",
                    name_dedup_key="joao-silva-2",
                    confidence_score=0.94,
                ),
                Person(
                    search_id=search_id,
                    full_name_normalized="Maria Souza",
                    name_dedup_key="maria-souza-2",
                    confidence_score=0.62,
                ),
            ]
            s.add_all(persons)
            s.flush()
            # Two persons linked to the same evidence — the M:N case
            # the join table exists for.
            s.add_all(
                [
                    EvidencePerson(evidence_id=ev.id, person_id=persons[0].id, weight=0.94),
                    EvidencePerson(evidence_id=ev.id, person_id=persons[1].id, weight=0.62),
                ]
            )
            s.commit()
            ev_id = ev.id
            joao_id = persons[0].id
            maria_id = persons[1].id

        resp = client.get(f"/api/dossiers/{dossier_id}")
        assert resp.status_code == 200
        evidence_items = resp.json()["evidence_items"]
        assert len(evidence_items) == 1
        item = evidence_items[0]
        assert item["id"] == ev_id
        # ``person_ids`` is sorted ascending so the wire shape is
        # deterministic across requests (operator caches + CDN
        # response-hashing rely on this).
        assert item["person_ids"] == sorted([joao_id, maria_id])

    def test_detail_surfaces_collection_result_person_ids(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        dossier_id, search_id, _ = _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-DET-CR-PERSONS",
            agent_name="Alice Investigator",
            classification="RESTRICTED",
            backend_status="FINAL",
        )

        with SessionLocal() as s:
            source = Source(name="Receita Federal", type="api", priority=1, health_status="ACTIVE")
            s.add(source)
            person = Person(
                search_id=search_id,
                full_name_normalized="Joao Silva",
                name_dedup_key="joao-cr",
                confidence_score=0.94,
            )
            evidence = Evidence(
                search_id=search_id,
                source="Receita Federal",
                source_url="https://receita.example/1",
                storage_path="x",
                sha256="c" * 64,
                content_type="application/pdf",
                read_only=True,
            )
            s.add_all([person, evidence])
            s.flush()
            s.add(EvidencePerson(evidence_id=evidence.id, person_id=person.id, weight=0.94))
            result = CollectionResult(
                search_id=search_id,
                source_id=source.id,
                status="consolidated",
                raw_data={"name": "Joao Silva"},
                size_bytes=10,
                content_hash=evidence.sha256,
                attempts=1,
                collected_at=datetime.now(UTC),
            )
            s.add(result)
            s.commit()
            person_id = person.id

        resp = client.get(f"/api/dossiers/{dossier_id}")
        assert resp.status_code == 200
        collection_result = resp.json()["collection_results"][0]
        assert collection_result["raw_data"] == {"name": "Joao Silva"}
        assert collection_result["technical_data"] == {}
        assert collection_result["person_ids"] == [person_id]

    def test_404_for_unknown_dossier(self, app_client) -> None:
        client, *_ = app_client
        resp = client.get("/api/dossiers/99999")
        assert resp.status_code == 404
        assert resp.json()["detail"] == "dossier_not_found"

    def test_403_when_investigator_views_other_users_dossier(self, app_client) -> None:
        client, SessionLocal, _user, _ = app_client
        # Fixture user is INVESTIGATOR — seed a dossier owned by someone else.
        dossier_id, _, _ = _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-OTHER-USER",
            agent_name="Other Owner",
        )
        resp = client.get(f"/api/dossiers/{dossier_id}")
        assert resp.status_code == 403
        assert resp.json()["detail"] == "insufficient_role"

    def test_403_writes_dossier_access_denied_audit_row(self, app_client) -> None:
        # Issue #155: every 403 on the detail endpoint must leave an
        # ``audit_logs`` row so a probe pattern is detectable.
        client, SessionLocal, user, _ = app_client
        dossier_id, _, owner_id = _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-PROBE",
            agent_name="Probe Owner",
        )

        resp = client.get(f"/api/dossiers/{dossier_id}")
        assert resp.status_code == 403

        with SessionLocal() as s:
            from database.models import AuditLog

            row = (
                s.query(AuditLog)
                .filter(AuditLog.action == "dossier.access_denied")
                .order_by(AuditLog.id.desc())
                .first()
            )
            assert row is not None
            assert row.entity_type == "dossiers"
            assert row.entity_id == str(dossier_id)
            assert row.actor == f"user:{user.id}"
            assert row.payload["requester_role"] == "INVESTIGATOR"
            assert row.payload["owner_id"] == owner_id
            assert row.payload["endpoint"] == "GET /api/dossiers/{dossier_id}"

    def test_supervisor_sees_same_team_dossier(self, app_client) -> None:
        # SUPERVISOR on Team A views a Team A investigator's dossier — 200.
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            team_a = Team(name="DET-SAME-TEAM-A")
            s.add(team_a)
            s.flush()
            team_a_id = team_a.id
            attached = s.get(User, user.id)
            attached.role = "SUPERVISOR"
            attached.team_id = team_a_id
            s.commit()

        dossier_id, _, _ = _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-SUP-SAME",
            agent_name="Same Team Agent",
            agent_team_id=team_a_id,
        )

        resp = client.get(f"/api/dossiers/{dossier_id}")
        assert resp.status_code == 200

    def test_403_when_supervisor_views_other_team_dossier(self, app_client) -> None:
        # SUPERVISOR on Team A viewing a Team B investigator's dossier — 403
        # with the existing dossier.access_denied audit trail (#155).
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            team_a = Team(name="DET-CROSS-TEAM-A")
            team_b = Team(name="DET-CROSS-TEAM-B")
            s.add_all([team_a, team_b])
            s.flush()
            team_a_id, team_b_id = team_a.id, team_b.id
            attached = s.get(User, user.id)
            attached.role = "SUPERVISOR"
            attached.team_id = team_a_id
            s.commit()

        dossier_id, _, owner_id = _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-SUP-CROSS",
            agent_name="Other Team Agent",
            agent_team_id=team_b_id,
        )

        resp = client.get(f"/api/dossiers/{dossier_id}")
        assert resp.status_code == 403
        assert resp.json()["detail"] == "insufficient_role"

        with SessionLocal() as s:
            from database.models import AuditLog

            row = (
                s.query(AuditLog)
                .filter(AuditLog.action == "dossier.access_denied")
                .order_by(AuditLog.id.desc())
                .first()
            )
            assert row is not None
            assert row.payload["requester_role"] == "SUPERVISOR"
            assert row.payload["owner_id"] == owner_id

    def test_evidence_items_filter_to_read_only_true(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        dossier_id, search_id, _ = _seed_dossier(SessionLocal, inquiry_code="INQ-EV", agent_name="A")
        with SessionLocal() as s:
            s.add(
                Evidence(
                    search_id=search_id,
                    source="A",
                    source_url="x",
                    storage_path="x",
                    sha256="r" * 64,
                    content_type="x",
                    read_only=True,
                )
            )
            s.add(
                Evidence(
                    search_id=search_id,
                    source="B",
                    source_url="x",
                    storage_path="x",
                    sha256="m" * 64,
                    content_type="x",
                    read_only=False,
                )
            )
            s.commit()

        resp = client.get(f"/api/dossiers/{dossier_id}")
        assert resp.status_code == 200
        shas = [item["sha256"] for item in resp.json()["evidence_items"]]
        assert shas == ["r" * 64]  # mutable evidence excluded

    def test_status_mapping_draft_to_in_progress(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        dossier_id, _, _ = _seed_dossier(SessionLocal, inquiry_code="INQ-DRAFT", agent_name="A", backend_status="DRAFT")
        resp = client.get(f"/api/dossiers/{dossier_id}")
        assert resp.status_code == 200
        assert resp.json()["status"] == "in_progress"

    def test_status_mapping_revoked_to_failed(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        dossier_id, _, _ = _seed_dossier(SessionLocal, inquiry_code="INQ-REV", agent_name="A", backend_status="REVOKED")
        resp = client.get(f"/api/dossiers/{dossier_id}")
        assert resp.status_code == 200
        assert resp.json()["status"] == "failed"


@pytest.mark.unit
class TestGetDossierPdf:
    """Tests for ``GET /api/dossiers/{id}/pdf`` (#154)."""

    def test_returns_presigned_url_and_writes_download_audit(self, app_client, monkeypatch) -> None:
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        dossier_id, _, _ = _seed_dossier(SessionLocal, inquiry_code="INQ-PDF", agent_name="A")

        # Stub the storage helper at the router's import site so the
        # test doesn't hit boto3 / MinIO. Capture the call args.
        captured: list[tuple[str, int, str | None]] = []

        def fake_url(storage_path: str, *, ttl_seconds: int = 300, filename: str | None = None) -> str:
            captured.append((storage_path, ttl_seconds, filename))
            return f"https://example-minio/{storage_path}?X-Amz-Signature=abc123"

        from src.dossier import router as dossier_router_mod

        monkeypatch.setattr(dossier_router_mod, "gerar_url_download_dossier", fake_url)

        resp = client.get(f"/api/dossiers/{dossier_id}/pdf")
        assert resp.status_code == 200
        body = resp.json()
        assert body["download_url"].startswith("https://example-minio/")
        assert "X-Amz-Signature" in body["download_url"]
        # Helper called once with the dossier's storage_path + 300s TTL.
        assert len(captured) == 1
        assert captured[0][1] == 300
        assert captured[0][0].startswith("buscas/")
        assert captured[0][2] == "dossie_INQ-PDF.pdf"

        with SessionLocal() as s:
            from database.models import AuditLog

            row = s.query(AuditLog).filter(AuditLog.action == "dossier.download").order_by(AuditLog.id.desc()).first()
            assert row is not None
            assert row.entity_type == "dossiers"
            assert row.entity_id == str(dossier_id)
            assert row.payload["ttl_seconds"] == 300
            assert row.payload["storage_path"].startswith("buscas/")

    def test_404_for_unknown_dossier(self, app_client) -> None:
        client, *_ = app_client
        resp = client.get("/api/dossiers/99999/pdf")
        assert resp.status_code == 404

    def test_403_when_investigator_views_other_users_dossier(self, app_client) -> None:
        client, SessionLocal, _user, _ = app_client
        dossier_id, _, _ = _seed_dossier(SessionLocal, inquiry_code="INQ-OTHER-PDF", agent_name="Other")

        resp = client.get(f"/api/dossiers/{dossier_id}/pdf")
        assert resp.status_code == 403

        with SessionLocal() as s:
            from database.models import AuditLog

            denied = (
                s.query(AuditLog)
                .filter(AuditLog.action == "dossier.access_denied")
                .order_by(AuditLog.id.desc())
                .first()
            )
            assert denied is not None
            assert denied.payload["endpoint"] == "GET /api/dossiers/{dossier_id}/pdf"
            # The download audit must NOT have been written — the user
            # never had permission to obtain the URL.
            download = s.query(AuditLog).filter(AuditLog.action == "dossier.download").first()
            assert download is None

    def test_403_when_supervisor_downloads_other_team_pdf(self, app_client) -> None:
        # SUPERVISOR on Team A cannot download a Team B investigator's
        # dossier PDF (#163). Same audit + no download row as the
        # INVESTIGATOR cross-owner case above.
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            team_a = Team(name="PDF-CROSS-TEAM-A")
            team_b = Team(name="PDF-CROSS-TEAM-B")
            s.add_all([team_a, team_b])
            s.flush()
            team_a_id, team_b_id = team_a.id, team_b.id
            attached = s.get(User, user.id)
            attached.role = "SUPERVISOR"
            attached.team_id = team_a_id
            s.commit()

        dossier_id, _, _ = _seed_dossier(
            SessionLocal,
            inquiry_code="INQ-PDF-CROSS",
            agent_name="Other Team Owner",
            agent_team_id=team_b_id,
        )

        resp = client.get(f"/api/dossiers/{dossier_id}/pdf")
        assert resp.status_code == 403

        with SessionLocal() as s:
            from database.models import AuditLog

            denied = (
                s.query(AuditLog)
                .filter(AuditLog.action == "dossier.access_denied")
                .order_by(AuditLog.id.desc())
                .first()
            )
            assert denied is not None
            assert denied.payload["requester_role"] == "SUPERVISOR"
            assert denied.payload["endpoint"] == "GET /api/dossiers/{dossier_id}/pdf"
            download = s.query(AuditLog).filter(AuditLog.action == "dossier.download").first()
            assert download is None

    def test_410_when_storage_object_missing(self, app_client, monkeypatch) -> None:
        client, SessionLocal, user, _ = app_client
        with SessionLocal() as s:
            attached = s.get(User, user.id)
            attached.role = "ADMINISTRATOR"
            s.commit()

        dossier_id, _, _ = _seed_dossier(SessionLocal, inquiry_code="INQ-GONE", agent_name="A")

        from src.dossier import router as dossier_router_mod

        monkeypatch.setattr(
            dossier_router_mod,
            "gerar_url_download_dossier",
            lambda _path, *, ttl_seconds=300, filename=None: None,
        )

        resp = client.get(f"/api/dossiers/{dossier_id}/pdf")
        assert resp.status_code == 410
        assert resp.json()["detail"] == "storage_object_missing"


@pytest.mark.unit
class TestApproveDossierFourEyes:
    """Self-approval must be blocked — four-eyes segregation of duties (#334 / #336)."""

    def test_creator_cannot_approve_own_dossier(self, app_client) -> None:
        client, SessionLocal, user, _ = app_client
        # The fixture's current user created ``_test_search_id`` — approving a
        # dossier on it is self-approval and must be refused.
        search_id = user._test_search_id  # type: ignore[attr-defined]

        with SessionLocal() as s:
            dossier = Dossier(
                search_id=search_id,
                generated_by=user.id,
                status="FINAL",
                classification="PUBLIC",
                size_bytes=10,
                storage_path="s3://x.pdf",
                sha256="a" * 64,
            )
            s.add(dossier)
            s.commit()
            dossier_id = dossier.id

        resp = client.post(
            f"/api/searches/{search_id}/dossiers/{dossier_id}/approve",
            json={"notes": "aprovado por mim mesmo"},
        )

        assert resp.status_code == 403
        assert resp.json()["detail"] == "self_approval_forbidden"

        # The denied attempt is recorded in the audit trail.
        with SessionLocal() as s:
            actions = [row.action for row in s.query(AuditLog).all()]
        assert "dossier.self_approval_denied" in actions
