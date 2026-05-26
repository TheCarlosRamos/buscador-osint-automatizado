"""Unit tests for the dossier-generation Celery task (issue #88).

The task glues :mod:`src.dossier.service` + :mod:`src.events.publisher_helpers`
together; the tests stub the storage upload (it would otherwise hit MinIO)
and capture the events emitted along each happy/sad path.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import CollectionResult, Dossier, Evidence, Inquiry, Search, User
from src.dossier import service as dossier_service
from src.events import EventType
from src.queue import dossier_tasks

_REAL_COMPILE_RAG_DOSSIE_FOR_PDF = dossier_tasks._compile_rag_dossie_for_pdf


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine, autocommit=False, autoflush=True, future=True)
    session = session_local()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture(autouse=True)
def stub_rag_enrichment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        dossier_tasks,
        "_compile_rag_dossie_for_pdf",
        lambda _data, *, excluded_evidence_ids=None: {"status": "stubbed", "vinculos": [], "resumo_llm": None},
    )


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
    return calls


@pytest.fixture(autouse=True)
def stub_tsa(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dossier_service, "_timestamp_pdf", lambda _bytes: "BASE64TSR=")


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
        assert result == {"dossier_id": dossier.id, "search_id": search.id}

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

    def test_rag_enrichment_uses_search_target_before_render(
        self,
        stub_session: Session,
        captured_events: list[dict],
        stub_upload: list[dict],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        search, user = _seed_search_with_user(stub_session)
        calls: list[dict] = []

        def _fake_enrichment(data: dict) -> dict:
            calls.append(data["search"])
            return {
                "resumo_llm": {"status": "ok", "text": "Resumo RAG"},
                "vinculos": [{"nome": "Maria", "tipo_vinculo": "profissional", "score_vinculo": 0.8}],
            }

        monkeypatch.setattr(dossier_tasks, "_compile_rag_dossie_for_pdf", _fake_enrichment)

        dossier_tasks.generate_dossier(search.id, user.id, "PUBLIC")

        assert len(calls) == 1
        assert calls[0]["id"] == search.id
        assert calls[0]["inquiry_id"] == search.inquiry_id
        assert calls[0]["query"] == "*"
        assert calls[0]["status"] == "completed"
        assert calls[0]["created_by"] == user.id

    def test_rag_enrichment_resolves_target_name_from_criteria_when_query_is_wildcard(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[dict] = []

        class _FakeCompiler:
            async def compile(self, **kwargs):
                calls.append(kwargs)
                return {"resumo_llm": {"status": "ok", "text": "Resumo RAG"}, "vinculos": []}

        monkeypatch.setattr(dossier_tasks, "_compile_rag_dossie_for_pdf", _REAL_COMPILE_RAG_DOSSIE_FOR_PDF)
        monkeypatch.setattr(dossier_tasks, "_new_rag_dossie_compiler", _FakeCompiler)

        dossier_tasks._compile_rag_dossie_for_pdf(
            {
                "search": {"id": 42, "inquiry_id": 7, "query": "*"},
                "criteria": [{"criterion_type": "name", "criterion_value": "Lazaro Barbosa de Sousa"}],
                "persons": [],
            }
        )

        assert calls[0]["target_name"] == "Lazaro Barbosa de Sousa"

    def test_rag_enrichment_compiles_using_search_alvo_id(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[dict] = []

        class _FakeCompiler:
            async def compile(self, **kwargs):
                calls.append(kwargs)
                return {"resumo_llm": {"status": "ok", "text": "Resumo RAG"}, "vinculos": []}

        monkeypatch.setattr(dossier_tasks, "_compile_rag_dossie_for_pdf", _REAL_COMPILE_RAG_DOSSIE_FOR_PDF)
        monkeypatch.setattr(dossier_tasks, "_new_rag_dossie_compiler", _FakeCompiler)

        payload = dossier_tasks._compile_rag_dossie_for_pdf(
            {"search": {"id": 42, "inquiry_id": 7, "query": "Joao Silva"}}
        )

        assert payload["resumo_llm"]["text"] == "Resumo RAG"
        assert calls == [
            {
                "alvo_id": "search_42",
                "inquiry_id": 7,
                "target_name": "Joao Silva",
                "include_explanations": False,
                "include_post_explanations": False,
                "include_summary": True,
                "post_explanation_limit": 0,
                "excluded_evidence_ids": [],
            }
        ]


@pytest.mark.unit
class TestGenerateDossierRevision:
    def test_completes_pending_revision_and_publishes_completed(
        self,
        stub_session: Session,
        captured_events: list[dict],
        stub_upload: list[dict],
    ) -> None:
        search, user = _seed_search_with_user(stub_session)
        original = Dossier(
            search_id=search.id,
            generated_by=user.id,
            status="SUPERSEDED",
            classification="PUBLIC",
            is_latest_version=False,
            size_bytes=10,
            storage_path="s3://old.pdf",
            sha256="o" * 64,
        )
        evidence_keep = Evidence(
            search_id=search.id,
            source="keep",
            source_url="https://example.test/keep",
            storage_path="buscas/keep",
            sha256="1" * 64,
            content_type="application/pdf",
            read_only=True,
        )
        evidence_drop = Evidence(
            search_id=search.id,
            source="drop",
            source_url="https://example.test/drop",
            storage_path="buscas/drop",
            sha256="2" * 64,
            content_type="application/pdf",
            read_only=True,
        )
        result_keep = CollectionResult(
            search_id=search.id,
            source_id=None,
            status="success",
            content_hash="3" * 64,
            collected_at=datetime.now(UTC),
        )
        result_drop = CollectionResult(
            search_id=search.id,
            source_id=None,
            status="success",
            content_hash="4" * 64,
            collected_at=datetime.now(UTC),
        )
        stub_session.add_all([original, evidence_keep, evidence_drop, result_keep, result_drop])
        stub_session.flush()
        revised = Dossier(
            search_id=search.id,
            parent_dossier_id=original.id,
            generated_by=user.id,
            status="DRAFT",
            classification="PUBLIC",
            revision_metadata={
                "requested_by_user_id": user.id,
                "excluded_evidence_ids": [evidence_drop.id],
                "excluded_result_ids": [result_drop.id],
            },
            size_bytes=0,
            storage_path="",
            sha256="",
        )
        stub_session.add(revised)
        stub_session.commit()

        result = dossier_tasks.generate_dossier_revision(revised.id)

        stub_session.refresh(revised)
        assert revised.status == "FINAL"
        assert revised.is_latest_version is True
        assert revised.sha256 == "c" * 64
        assert result == {"dossier_id": revised.id, "search_id": search.id}
        assert len(stub_upload) == 1
        assert stub_upload[0]["id_busca"] == search.id

        completed = captured_events[-1]
        assert completed["event_type"] == EventType.DOSSIER_GENERATION_COMPLETED
        assert completed["dossier_id"] == revised.id
        assert completed["details"]["parent_dossier_id"] == original.id

    def test_restores_parent_when_revision_render_fails(
        self,
        stub_session: Session,
        captured_events: list[dict],
        stub_upload: list[dict],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        search, user = _seed_search_with_user(stub_session)
        original = Dossier(
            search_id=search.id,
            generated_by=user.id,
            status="SUPERSEDED",
            classification="PUBLIC",
            is_latest_version=False,
            size_bytes=10,
            storage_path="s3://old.pdf",
            sha256="o" * 64,
        )
        revised = Dossier(
            search_id=search.id,
            parent_dossier_id=1,
            generated_by=user.id,
            status="DRAFT",
            classification="PUBLIC",
            revision_metadata={"requested_by_user_id": user.id},
            size_bytes=0,
            storage_path="",
            sha256="",
        )
        stub_session.add(original)
        stub_session.flush()
        revised.parent_dossier_id = original.id
        stub_session.add(revised)
        stub_session.commit()

        def fail_render(*_args, **_kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr(dossier_tasks, "render_dossier_pdf", fail_render)

        with pytest.raises(RuntimeError):
            dossier_tasks.generate_dossier_revision(revised.id)

        stub_session.refresh(original)
        stub_session.refresh(revised)
        assert original.status == "FINAL"
        assert original.is_latest_version is True
        assert revised.status == "REVOKED"
        assert revised.is_latest_version is False
        failed = captured_events[-1]
        assert failed["event_type"] == EventType.DOSSIER_GENERATION_FAILED
        assert failed["dossier_id"] == revised.id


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


# ---------------------------------------------------------------------------
# Issue #299 — revision passes excluded IDs to RAG; dossier_version set
# ---------------------------------------------------------------------------


def _seed_revision(db: Session, *, evidence_ids: list[int] | None = None) -> tuple:
    """Seed a parent dossier + draft revision and return (search, user, parent, revised)."""
    from datetime import UTC, datetime

    user = User(
        name="Rev Agent",
        email=f"rev-{id(db)}@example.com",
        password_hash="x",
        role="INVESTIGATOR",
        status="active",
    )
    db.add(user)
    db.flush()
    inquiry = Inquiry(code=f"INQ-REV-{id(db)}")
    db.add(inquiry)
    db.flush()
    search = Search(inquiry_id=inquiry.id, query="Joao Silva", status="completed", created_by=user.id)
    db.add(search)
    db.flush()

    parent = Dossier(
        search_id=search.id,
        generated_by=user.id,
        status="SUPERSEDED",
        classification="PUBLIC",
        is_latest_version=False,
        size_bytes=10,
        storage_path="s3://parent.pdf",
        sha256="p" * 64,
    )
    db.add(parent)
    db.flush()

    revised = Dossier(
        search_id=search.id,
        parent_dossier_id=parent.id,
        generated_by=user.id,
        status="DRAFT",
        classification="PUBLIC",
        revision_metadata={
            "requested_by_user_id": user.id,
            "parent_dossier_id": parent.id,
            "excluded_evidence_ids": evidence_ids or [],
            "excluded_result_ids": [],
        },
        size_bytes=0,
        storage_path="",
        sha256="",
    )
    db.add(revised)
    db.commit()
    return search, user, parent, revised


@pytest.mark.unit
class TestRevisionRagFiltering:
    """Issue #299 — generate_dossier_revision must pass excluded IDs to RAG."""

    def test_revision_passes_excluded_evidence_ids_to_rag(
        self,
        stub_session: Session,
        captured_events: list[dict],
        stub_upload: list[dict],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        search, user, parent, revised = _seed_revision(stub_session, evidence_ids=[10, 23])

        rag_calls: list[dict] = []

        def _capture(data, *, excluded_evidence_ids=None):
            rag_calls.append({"data": data, "excluded_evidence_ids": excluded_evidence_ids})
            return {"status": "ok", "vinculos": [], "resumo_llm": None}

        monkeypatch.setattr(dossier_tasks, "_compile_rag_dossie_for_pdf", _capture)

        dossier_tasks.generate_dossier_revision(revised.id)

        assert len(rag_calls) == 1
        assert rag_calls[0]["excluded_evidence_ids"] == [10, 23]

    def test_revision_sets_dossier_version_2_when_has_parent(
        self,
        stub_session: Session,
        captured_events: list[dict],
        stub_upload: list[dict],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        search, user, parent, revised = _seed_revision(stub_session)

        received_data: list[dict] = []

        def _capture(data, *, excluded_evidence_ids=None):
            received_data.append(data)
            return {"status": "ok", "vinculos": [], "resumo_llm": None}

        monkeypatch.setattr(dossier_tasks, "_compile_rag_dossie_for_pdf", _capture)

        dossier_tasks.generate_dossier_revision(revised.id)

        assert received_data[0]["dossier_version"] == 2

    def test_compile_rag_dossie_for_pdf_forwards_excluded_ids_to_compiler(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        compile_calls: list[dict] = []

        class _FakeCompiler:
            async def compile(self, **kwargs):
                compile_calls.append(kwargs)
                return {"resumo_llm": {"status": "ok"}, "vinculos": []}

        monkeypatch.setattr(dossier_tasks, "_compile_rag_dossie_for_pdf", _REAL_COMPILE_RAG_DOSSIE_FOR_PDF)
        monkeypatch.setattr(dossier_tasks, "_new_rag_dossie_compiler", _FakeCompiler)

        dossier_tasks._compile_rag_dossie_for_pdf(
            {"search": {"id": 42, "inquiry_id": 7, "query": "Joao Silva"}},
            excluded_evidence_ids=[5, 99],
        )

        assert compile_calls[0]["excluded_evidence_ids"] == [5, 99]

    def test_compile_rag_dossie_for_pdf_defaults_to_empty_exclusions(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        compile_calls: list[dict] = []

        class _FakeCompiler:
            async def compile(self, **kwargs):
                compile_calls.append(kwargs)
                return {"resumo_llm": {"status": "ok"}, "vinculos": []}

        monkeypatch.setattr(dossier_tasks, "_compile_rag_dossie_for_pdf", _REAL_COMPILE_RAG_DOSSIE_FOR_PDF)
        monkeypatch.setattr(dossier_tasks, "_new_rag_dossie_compiler", _FakeCompiler)

        dossier_tasks._compile_rag_dossie_for_pdf(
            {"search": {"id": 42, "inquiry_id": 7, "query": "Joao Silva"}},
        )

        assert compile_calls[0]["excluded_evidence_ids"] == []
