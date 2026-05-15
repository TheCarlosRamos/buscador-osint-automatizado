"""Unit tests for the dossier-generation Celery task (issue #88).

The task glues :mod:`src.dossier.service` + :mod:`src.events.publisher_helpers`
together; the tests stub the storage upload (it would otherwise hit MinIO)
and capture the events emitted along each happy/sad path.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import AuditLog, Dossier, Evidence, Inquiry, Search, User
from src.dossier import service as dossier_service
from src.events import EventType
from src.queue import dossier_tasks


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=True, future=True)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def stub_session(monkeypatch: pytest.MonkeyPatch, db: Session) -> Session:
    """Make the task's ``SessionLocal()`` return our test session.

    The task opens a fresh ``SessionLocal()``; we hijack the constructor so
    every call inside the test points at the in-memory engine the rest of
    the fixtures wrote to. ``close()`` is a no-op here — the ``db`` fixture
    owns lifecycle.
    """

    def _factory() -> Session:
        return _NoCloseProxy(db)

    monkeypatch.setattr(dossier_tasks, "SessionLocal", _factory)
    return db


class _NoCloseProxy:
    """Wraps the test Session so the task's ``finally: session.close()``
    doesn't tear down the fixture's session."""

    def __init__(self, target: Session) -> None:
        self._target = target

    def __getattr__(self, name: str):
        return getattr(self._target, name)

    def close(self) -> None:
        pass


@pytest.fixture
def captured_events(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Capture every ``publish_event`` call made inside the task module."""
    calls: list[dict] = []

    def _fake(publisher, *, event_type, search_id, dossier_id=None, user_id=None, details=None, **_kw):
        calls.append(
            {
                "event_type": event_type,
                "search_id": search_id,
                "dossier_id": dossier_id,
                "user_id": user_id,
                "details": details or {},
            }
        )

    monkeypatch.setattr(dossier_tasks, "publish_event", _fake)
    # The dossier service also publishes via its own import — patch there too
    # so the STARTED event from create_dossier is captured.
    monkeypatch.setattr(dossier_service, "publish_event", _fake)
    monkeypatch.setattr(dossier_tasks, "_get_publisher", lambda: object())
    return calls


@pytest.fixture
def stub_upload(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Stub the MinIO upload helper used by ``create_dossier``."""
    calls: list[dict] = []

    def _fake(id_busca: int, arquivo_bytes: bytes, nome: str = "relatorio_final.pdf") -> dict:
        calls.append({"id_busca": id_busca, "size": len(arquivo_bytes), "nome": nome})
        return {
            "caminho_storage": f"buscas/{id_busca}/dossies/{nome}",
            "hash": "c" * 64,
        }

    monkeypatch.setattr(dossier_service, "fazer_upload_dossier", _fake)
    monkeypatch.setattr(dossier_service, "_timestamp_pdf", lambda _bytes: "BASE64TSR=")
    return calls


def _seed_search_with_user(db: Session) -> tuple[Search, User]:
    user = User(
        name="Agent",
        email="agent-task@example.com",
        password_hash="placeholder",
        role="INVESTIGATOR",
        status="active",
    )
    db.add(user)
    db.flush()
    inquiry = Inquiry(code="INQ-TASK-1")
    db.add(inquiry)
    db.flush()
    search = Search(inquiry_id=inquiry.id, query="*", status="completed", created_by=user.id)
    db.add(search)
    db.flush()
    return search, user


@pytest.mark.unit
class TestGenerateDossierHappyPath:
    def test_creates_dossier_and_publishes_completed(
        self,
        stub_session: Session,
        captured_events: list[dict],
        stub_upload: list[dict],
    ) -> None:
        search, user = _seed_search_with_user(stub_session)

        result = dossier_tasks.generate_dossier(search.id, user.id, "RESTRICTED")

        # Row persisted.
        dossier = stub_session.query(Dossier).filter(Dossier.search_id == search.id).first()
        assert dossier is not None
        assert dossier.classification == "RESTRICTED"
        assert dossier.sha256 == "c" * 64
        assert dossier.size_bytes > 0
        assert result == {"dossier_id": dossier.id, "search_id": search.id, "version_number": 1}

        # Storage hit exactly once with the placeholder bytes.
        assert len(stub_upload) == 1
        assert stub_upload[0]["id_busca"] == search.id

        # Event sequence: STARTED (from create_dossier) → COMPLETED (from task).
        types = [e["event_type"] for e in captured_events]
        assert types == [
            EventType.DOSSIER_GENERATION_STARTED,
            EventType.DOSSIER_GENERATION_COMPLETED,
        ]
        completed = captured_events[-1]
        assert completed["search_id"] == search.id
        assert completed["dossier_id"] == dossier.id
        assert completed["details"]["sha256"] == "c" * 64
        assert completed["details"]["classification"] == "RESTRICTED"

    def test_status_transitions_to_final_on_success(
        self,
        stub_session: Session,
        captured_events: list[dict],
        stub_upload: list[dict],
    ) -> None:
        # Issue #65: the worker must flip ``DRAFT`` → ``FINAL`` so the
        # list/detail endpoints surface ``status="completed"``.
        search, user = _seed_search_with_user(stub_session)

        dossier_tasks.generate_dossier(search.id, user.id, "PUBLIC")

        dossier = stub_session.query(Dossier).filter(Dossier.search_id == search.id).first()
        assert dossier is not None
        assert dossier.status == "FINAL"

    def test_revision_creates_v2_and_supersedes_previous(
        self,
        stub_session: Session,
        captured_events: list[dict],
        stub_upload: list[dict],
    ) -> None:
        search, user = _seed_search_with_user(stub_session)
        ev = Evidence(
            search_id=search.id,
            source="DODF",
            source_url="https://example.test",
            storage_path="evidence/path",
            sha256="e" * 64,
            content_type="application/pdf",
            read_only=True,
        )
        stub_session.add(ev)
        previous = Dossier(
            search_id=search.id,
            generated_by=user.id,
            status="FINAL",
            classification="PUBLIC",
            version_number=1,
            is_latest_version=True,
            size_bytes=10,
            storage_path="s3://v1.pdf",
            sha256="d" * 64,
            tsa_token="BASE64TSR=",
        )
        stub_session.add(previous)
        stub_session.flush()
        stub_session.execute(
            text(
                "CREATE UNIQUE INDEX uq_test_dossiers_latest_per_search "
                "ON dossiers(search_id) WHERE is_latest_version IS 1"
            )
        )

        result = dossier_tasks.generate_dossier(
            search.id,
            user.id,
            "PUBLIC",
            [ev.id],
            [],
            "Remoção de resultado fora de escopo",
            previous.id,
        )

        assert result["version_number"] == 2
        assert previous.status == "SUPERSEDED"
        assert previous.is_latest_version is False
        latest = stub_session.get(Dossier, result["dossier_id"])
        assert latest is not None
        assert latest.version_number == 2
        assert latest.is_latest_version is True
        assert latest.supersedes_dossier_id == previous.id
        assert latest.revision_metadata["omitted_evidence_ids"] == [ev.id]
        audit = stub_session.query(AuditLog).filter(AuditLog.action == "dossier.revision_completed").one()
        assert audit.user_id == user.id
        assert audit.payload["justification"] == "Remoção de resultado fora de escopo"


@pytest.mark.unit
class TestGenerateDossierFailurePaths:
    def test_publishes_failed_when_search_missing(
        self,
        stub_session: Session,
        captured_events: list[dict],
        stub_upload: list[dict],
    ) -> None:
        from src.dossier.service import UnknownSearchError

        with pytest.raises(UnknownSearchError):
            dossier_tasks.generate_dossier(99999, 1, "PUBLIC")

        # No upload took place — failure happened during preparar_dados.
        assert stub_upload == []

        # Exactly one FAILED event with the typed exception name.
        assert len(captured_events) == 1
        evt = captured_events[0]
        assert evt["event_type"] == EventType.DOSSIER_GENERATION_FAILED
        assert evt["search_id"] == 99999
        assert evt["details"]["type"] == "UnknownSearchError"

    def test_publishes_failed_with_typed_code_when_dossier_already_exists(
        self,
        stub_session: Session,
        captured_events: list[dict],
        stub_upload: list[dict],
    ) -> None:
        from src.dossier.service import DossierAlreadyExistsError

        search, user = _seed_search_with_user(stub_session)
        # Pre-seed a dossier so create_dossier raises.
        existing = Dossier(
            search_id=search.id,
            generated_by=user.id,
            status="DRAFT",
            classification="PUBLIC",
            size_bytes=10,
            storage_path="s3://x.pdf",
            sha256="d" * 64,
        )
        stub_session.add(existing)
        stub_session.flush()

        with pytest.raises(DossierAlreadyExistsError):
            dossier_tasks.generate_dossier(search.id, user.id, "RESTRICTED")

        # The DossierAlreadyExistsError check fires *before* the upload, so no
        # upload should have happened.
        assert stub_upload == []

        # FAILED event must carry the typed code so frontends can branch.
        failed = [e for e in captured_events if e["event_type"] == EventType.DOSSIER_GENERATION_FAILED]
        assert len(failed) == 1
        assert failed[0]["details"]["code"] == "dossier_already_exists"
        assert failed[0]["details"]["type"] == "DossierAlreadyExistsError"

    def test_publishes_failed_on_invalid_classification(
        self,
        stub_session: Session,
        captured_events: list[dict],
        stub_upload: list[dict],
    ) -> None:
        from src.dossier.service import InvalidClassificationError

        search, user = _seed_search_with_user(stub_session)

        with pytest.raises(InvalidClassificationError):
            dossier_tasks.generate_dossier(search.id, user.id, "TOP_SECRET")

        failed = [e for e in captured_events if e["event_type"] == EventType.DOSSIER_GENERATION_FAILED]
        assert len(failed) == 1
        assert failed[0]["details"]["type"] == "InvalidClassificationError"

    def test_revoked_transition_targets_latest_draft_deterministically(
        self,
        stub_session: Session,
    ) -> None:
        search, user = _seed_search_with_user(stub_session)
        old_draft = Dossier(
            search_id=search.id,
            generated_by=user.id,
            status="DRAFT",
            classification="PUBLIC",
            version_number=1,
            is_latest_version=False,
            size_bytes=10,
            storage_path="s3://old-draft.pdf",
            sha256="a" * 64,
        )
        latest_draft = Dossier(
            search_id=search.id,
            generated_by=user.id,
            status="DRAFT",
            classification="PUBLIC",
            version_number=2,
            is_latest_version=True,
            size_bytes=10,
            storage_path="s3://latest-draft.pdf",
            sha256="b" * 64,
        )
        final_dossier = Dossier(
            search_id=search.id,
            generated_by=user.id,
            status="FINAL",
            classification="PUBLIC",
            version_number=3,
            is_latest_version=True,
            size_bytes=10,
            storage_path="s3://final.pdf",
            sha256="c" * 64,
        )
        stub_session.add_all([old_draft, latest_draft, final_dossier])
        stub_session.flush()

        dossier_tasks._mark_existing_dossier_revoked(stub_session, search.id)

        assert old_draft.status == "DRAFT"
        assert latest_draft.status == "REVOKED"
        assert final_dossier.status == "FINAL"


@pytest.mark.unit
class TestRendererIntegration:
    """Sanity-check that the task wires the real ReportLab renderer (issue #17).

    Asserts the persisted bytes look like a real PDF and are substantially
    larger than the historical placeholder (~400 bytes), which guards
    against an accidental regression that re-introduces a stub renderer.
    """

    def test_persisted_size_is_real_pdf(
        self,
        stub_session: Session,
        captured_events: list[dict],
        stub_upload: list[dict],
    ) -> None:
        search, user = _seed_search_with_user(stub_session)

        dossier_tasks.generate_dossier(search.id, user.id, "PUBLIC")

        # The placeholder produced ~400 bytes; the real renderer's cover +
        # 6 empty-data sections still pushes well past 2KB.
        assert stub_upload[0]["size"] > 2000
