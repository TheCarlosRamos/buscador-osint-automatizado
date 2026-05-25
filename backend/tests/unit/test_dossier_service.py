"""Unit tests for :mod:`src.dossier.service` (issue #74)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import (
    AuditLog,
    CollectionResult,
    Evidence,
    EvidencePerson,
    Inquiry,
    Person,
    Search,
    User,
)
from src.dossier import service as dossier_service
from src.dossier.service import (
    DossierAlreadyExistsError,
    InvalidClassificationError,
    InvalidDossierRevisionStateError,
    InvalidRevisionTargetsError,
    UnknownDossierError,
    UnknownSearchError,
    can_view_dossier,
    create_dossier,
    get_dossier_por_busca,
    get_dossier_por_id,
    preparar_dados_para_relatorio,
    request_dossier_revision,
)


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


@pytest.fixture(autouse=True)
def _stub_dossier_tsa(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dossier_service, "_timestamp_pdf", lambda _bytes: "BASE64TSR=")


def _make_user(db: Session, *, email: str = "agent@example.com") -> User:
    user = User(
        name="Agent",
        email=email,
        password_hash="placeholder",
        role="SUPERVISOR",
        status="active",
    )
    db.add(user)
    db.flush()
    return user


def _make_search(db: Session, *, code: str = "INQ-DO-1") -> Search:
    inquiry = Inquiry(code=code)
    db.add(inquiry)
    db.flush()
    search = Search(inquiry_id=inquiry.id, query="dossier-query")
    db.add(search)
    db.flush()
    return search


def _patch_upload(monkeypatch: pytest.MonkeyPatch, hash_hex: str = "a" * 64) -> dict[str, list]:
    """Replace ``fazer_upload_dossier`` with a recording stub. Returns a dict
    with a ``"calls"`` list so tests can assert on what the service handed off."""
    state: dict[str, list] = {"calls": []}

    def fake(id_busca: int, arquivo_bytes: bytes, nome: str = "relatorio_final.pdf") -> dict:
        state["calls"].append({"id_busca": id_busca, "size": len(arquivo_bytes), "nome": nome})
        return {
            "caminho_storage": f"buscas/{id_busca}/dossies/{nome}",
            "hash": hash_hex,
        }

    monkeypatch.setattr(dossier_service, "fazer_upload_dossier", fake)
    return state


@pytest.mark.unit
class TestCreateDossier:
    def test_persists_with_hash_and_path_from_storage(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        agent = _make_user(db)
        upload = _patch_upload(monkeypatch, hash_hex="b" * 64)

        dossier = create_dossier(
            db,
            id_busca=search.id,
            id_gerado_por=agent.id,
            arquivo_bytes=b"%PDF-1.4 ...",
            classificacao="RESTRICTED",
        )

        assert dossier.id is not None
        assert dossier.search_id == search.id
        assert dossier.generated_by == agent.id
        assert dossier.status == "DRAFT"
        assert dossier.classification == "RESTRICTED"
        assert dossier.is_latest_version is True
        assert dossier.revision_metadata == {}
        assert dossier.sha256 == "b" * 64
        assert dossier.storage_path.endswith("relatorio_final.pdf")
        assert dossier.size_bytes == len(b"%PDF-1.4 ...")
        assert dossier.version_number == 1
        assert dossier.is_latest_version is True

        # Storage was called exactly once with the same bytes count.
        assert len(upload["calls"]) == 1
        assert upload["calls"][0]["id_busca"] == search.id
        assert upload["calls"][0]["size"] == len(b"%PDF-1.4 ...")

    def test_rejects_duplicate_dossier_for_same_search(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        agent = _make_user(db)
        _patch_upload(monkeypatch)

        create_dossier(db, search.id, agent.id, b"x", "PUBLIC")

        with pytest.raises(DossierAlreadyExistsError):
            create_dossier(db, search.id, agent.id, b"y", "PUBLIC")

    def test_rejects_unknown_classification(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        agent = _make_user(db)
        # Upload mock should not even be called — fail loudly if it is.
        monkeypatch.setattr(
            dossier_service,
            "fazer_upload_dossier",
            lambda *a, **kw: pytest.fail("upload should not be called"),
        )

        with pytest.raises(InvalidClassificationError):
            create_dossier(db, search.id, agent.id, b"x", "TOP-SECRET")

    def test_rejects_unknown_search(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        agent = _make_user(db, email="ghost@example.com")
        monkeypatch.setattr(
            dossier_service,
            "fazer_upload_dossier",
            lambda *a, **kw: pytest.fail("upload should not be called"),
        )

        with pytest.raises(UnknownSearchError):
            create_dossier(db, 9999, agent.id, b"x", "PUBLIC")

    def test_audit_row_carries_sha_and_classification(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        agent = _make_user(db, email="audit@example.com")
        _patch_upload(monkeypatch, hash_hex="c" * 64)

        dossier = create_dossier(db, search.id, agent.id, b"abc", "CONFIDENTIAL")

        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "dossier.create")).scalars())
        assert len(rows) == 1
        assert rows[0].entity_type == "dossiers"
        assert rows[0].payload["sha256"] == dossier.sha256
        assert rows[0].payload["classification"] == "CONFIDENTIAL"
        assert rows[0].actor == f"user:{agent.id}"
        assert rows[0].user_id == agent.id

    def test_accepts_portuguese_classifications(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        agent = _make_user(db, email="pt@example.com")
        _patch_upload(monkeypatch)
        dossier = create_dossier(db, search.id, agent.id, b"x", "RESTRITO")
        assert dossier.classification == "RESTRITO"

    def test_publishes_dossier_generation_started_when_publisher_provided(
        self, db: Session, monkeypatch: pytest.MonkeyPatch
    ):
        """SSE subscribers see the dossier appear (#18). When the caller
        doesn't pass a publisher (default), nothing is published — the
        service behaviour is otherwise unchanged."""
        search = _make_search(db)
        agent = _make_user(db, email="evt@example.com")
        _patch_upload(monkeypatch)

        class _RecordingPublisher:
            def __init__(self) -> None:
                self.calls: list[dict] = []

            def publish_json(self, topic, payload, key=None):
                self.calls.append({"topic": topic, "payload": payload, "key": key})

        publisher = _RecordingPublisher()
        dossier = create_dossier(
            db,
            id_busca=search.id,
            id_gerado_por=agent.id,
            arquivo_bytes=b"x",
            classificacao="PUBLIC",
            publisher=publisher,  # type: ignore[arg-type]
        )

        assert len(publisher.calls) == 1
        call = publisher.calls[0]
        assert call["payload"]["event_type"] == "DOSSIER_GENERATION_STARTED"
        assert call["payload"]["search_id"] == str(search.id)
        assert call["payload"]["dossier_id"] == str(dossier.id)
        assert call["payload"]["details"]["classification"] == "PUBLIC"


@pytest.mark.unit
class TestGetDossierLookups:
    def test_get_por_id_round_trip(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        agent = _make_user(db)
        _patch_upload(monkeypatch)
        created = create_dossier(db, search.id, agent.id, b"x", "PUBLIC")

        loaded = get_dossier_por_id(db, created.id)
        assert loaded is not None
        assert loaded.id == created.id

    def test_get_por_id_returns_none_for_unknown(self, db: Session):
        assert get_dossier_por_id(db, 9999) is None

    def test_get_por_busca_round_trip(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        agent = _make_user(db, email="por-busca@example.com")
        _patch_upload(monkeypatch)
        created = create_dossier(db, search.id, agent.id, b"x", "PUBLIC")

        loaded = get_dossier_por_busca(db, search.id)
        assert loaded is not None
        assert loaded.id == created.id

    def test_get_por_busca_returns_none_when_no_dossier(self, db: Session):
        search = _make_search(db, code="INQ-NO-DOSSIER")
        assert get_dossier_por_busca(db, search.id) is None


@pytest.mark.unit
class TestRequestDossierRevision:
    def test_supersedes_previous_latest_and_creates_pending_revision(
        self,
        db: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        search = _make_search(db, code="INQ-REV-1")
        owner = _make_user(db, email="owner@example.com")
        _patch_upload(monkeypatch)
        original = create_dossier(db, search.id, owner.id, b"x", "PUBLIC")
        original.status = "FINAL"
        evidence_a = Evidence(
            search_id=search.id,
            source="receita",
            source_url="https://example.test/a",
            storage_path="buscas/a",
            sha256="1" * 64,
            content_type="application/pdf",
            read_only=True,
        )
        evidence_b = Evidence(
            search_id=search.id,
            source="serasa",
            source_url="https://example.test/b",
            storage_path="buscas/b",
            sha256="2" * 64,
            content_type="application/pdf",
            read_only=True,
        )
        result_a = CollectionResult(
            search_id=search.id,
            source_id=None,
            status="success",
            content_hash="a" * 64,
            collected_at=datetime.now(UTC),
        )
        result_b = CollectionResult(
            search_id=search.id,
            source_id=None,
            status="success",
            content_hash="b" * 64,
            collected_at=datetime.now(UTC),
        )
        db.add_all([evidence_a, evidence_b, result_a, result_b])
        db.flush()

        revised = request_dossier_revision(
            db,
            search_id=search.id,
            dossier_id=original.id,
            requested_by_user_id=999,
            justification="Remocao de falsos positivos",
            excluded_evidence_ids=[evidence_a.id, evidence_b.id, evidence_a.id],
            excluded_result_ids=[result_a.id, result_b.id, result_a.id],
        )

        assert original.status == "SUPERSEDED"
        assert original.is_latest_version is False
        assert revised.parent_dossier_id == original.id
        assert revised.generated_by == original.generated_by
        assert revised.status == "DRAFT"
        assert revised.is_latest_version is True
        assert revised.classification == original.classification
        assert revised.revision_metadata["justification"] == "Remocao de falsos positivos"
        assert revised.revision_metadata["excluded_evidence_ids"] == [evidence_a.id, evidence_b.id]
        assert revised.revision_metadata["excluded_result_ids"] == [result_a.id, result_b.id]

    def test_rejects_non_final_or_non_latest_dossier(self, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        search = _make_search(db, code="INQ-REV-STATE")
        owner = _make_user(db, email="state@example.com")
        _patch_upload(monkeypatch)
        original = create_dossier(db, search.id, owner.id, b"x", "PUBLIC")

        with pytest.raises(InvalidDossierRevisionStateError):
            request_dossier_revision(
                db,
                search_id=search.id,
                dossier_id=original.id,
                requested_by_user_id=owner.id,
                justification="Sem estado final",
            )

    def test_rejects_blank_justification(self, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        search = _make_search(db, code="INQ-REV-BLANK")
        owner = _make_user(db, email="blank@example.com")
        _patch_upload(monkeypatch)
        original = create_dossier(db, search.id, owner.id, b"x", "PUBLIC")
        original.status = "FINAL"
        db.flush()

        with pytest.raises(InvalidDossierRevisionStateError, match="justification"):
            request_dossier_revision(
                db,
                search_id=search.id,
                dossier_id=original.id,
                requested_by_user_id=owner.id,
                justification="   ",
            )

    def test_rejects_unknown_dossier(self, db: Session) -> None:
        with pytest.raises(UnknownDossierError):
            request_dossier_revision(
                db,
                search_id=123,
                dossier_id=999,
                requested_by_user_id=1,
                justification="Inexistente",
            )

    def test_rejects_excluded_ids_from_other_searches(self, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        search = _make_search(db, code="INQ-REV-FILTER")
        other_search = _make_search(db, code="INQ-REV-OTHER")
        owner = _make_user(db, email="filters@example.com")
        _patch_upload(monkeypatch)
        original = create_dossier(db, search.id, owner.id, b"x", "PUBLIC")
        original.status = "FINAL"
        db.flush()

        foreign_evidence = Evidence(
            search_id=other_search.id,
            source="outra",
            source_url="https://example.test/outra",
            storage_path="buscas/outra",
            sha256="f" * 64,
            content_type="application/pdf",
            read_only=True,
        )
        db.add(foreign_evidence)
        foreign_result = CollectionResult(
            search_id=other_search.id,
            source_id=None,
            status="success",
            content_hash="0" * 64,
            collected_at=datetime.now(UTC),
        )
        db.add(foreign_result)
        db.flush()

        with pytest.raises(InvalidRevisionTargetsError) as exc_info:
            request_dossier_revision(
                db,
                search_id=search.id,
                dossier_id=original.id,
                requested_by_user_id=owner.id,
                justification="Filtro invalido",
                excluded_evidence_ids=[foreign_evidence.id],
                excluded_result_ids=[foreign_result.id],
            )
        assert exc_info.value.field == "excluded_evidence_ids"

    def test_maps_concurrent_latest_conflict_to_state_error(
        self,
        db: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        search = _make_search(db, code="INQ-REV-RACE")
        owner = _make_user(db, email="race@example.com")
        _patch_upload(monkeypatch)
        original = create_dossier(db, search.id, owner.id, b"x", "PUBLIC")
        original.status = "FINAL"
        db.flush()

        real_flush = db.flush
        flush_calls = {"count": 0}

        def guarded_flush(*args, **kwargs):
            flush_calls["count"] += 1
            # Session autoflush may fire once before the SELECT ... FOR UPDATE;
            # raise on the final flush that persists the new latest-version row.
            if flush_calls["count"] == 3:
                raise IntegrityError("latest dossier conflict", None, None)
            return real_flush(*args, **kwargs)

        monkeypatch.setattr(db, "flush", guarded_flush)

        with pytest.raises(InvalidDossierRevisionStateError) as exc_info:
            request_dossier_revision(
                db,
                search_id=search.id,
                dossier_id=original.id,
                requested_by_user_id=owner.id,
                justification="Concurrente",
            )

        assert "concurrent revision" in str(exc_info.value)

    def test_audits_revision_with_old_new_ids(self, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        search = _make_search(db, code="INQ-REV-AUDIT")
        owner = _make_user(db, email="audit-rev@example.com")
        _patch_upload(monkeypatch)
        original = create_dossier(db, search.id, owner.id, b"x", "CONFIDENTIAL")
        original.status = "FINAL"
        db.flush()

        revised = request_dossier_revision(
            db,
            search_id=search.id,
            dossier_id=original.id,
            requested_by_user_id=owner.id,
            justification="Corrigir recorte",
            excluded_evidence_ids=[],
            excluded_result_ids=[],
        )

        audit = db.execute(select(AuditLog).where(AuditLog.action == "dossier.revised")).scalar_one()
        assert audit.entity_id == str(revised.id)
        assert audit.payload["old_dossier_id"] == original.id
        assert audit.payload["new_dossier_id"] == revised.id
        assert audit.payload["justification"] == "Corrigir recorte"


@pytest.mark.unit
class TestPrepararDadosParaRelatorio:
    def _make_evidence(self, db: Session, search: Search, *, source: str, read_only: bool = True) -> Evidence:
        ev = Evidence(
            search_id=search.id,
            source=source,
            source_url=f"https://example.test/{source}",
            storage_path=f"buscas/{search.id}/{source}",
            sha256="0" * 64,
            content_type="application/pdf",
            read_only=read_only,
        )
        db.add(ev)
        db.flush()
        return ev

    def test_includes_search_criteria_and_consolidated_evidences(self, db: Session):
        search = _make_search(db)
        # Two consolidated (read_only=True) and one in-review (read_only=False).
        self._make_evidence(db, search, source="receita")
        self._make_evidence(db, search, source="serasa")
        self._make_evidence(db, search, source="under-review", read_only=False)

        report = preparar_dados_para_relatorio(db, search.id)
        assert report["search"]["id"] == search.id
        assert report["criteria"] == []
        assert len(report["evidences"]) == 2
        assert {e["source"] for e in report["evidences"]} == {"receita", "serasa"}
        # Filter excludes the under-review row (read_only=False).
        assert "under-review" not in {e["source"] for e in report["evidences"]}

    def test_returns_plain_dict_no_orm_objects(self, db: Session):
        """The PDF engine (#17) must not get coupled to SQLAlchemy. Pin
        that the aggregator returns primitives only, not ORM rows."""
        search = _make_search(db, code="INQ-NO-ORM")
        report = preparar_dados_para_relatorio(db, search.id)
        for evidence_dict in report["evidences"]:
            assert isinstance(evidence_dict, dict)
        assert isinstance(report["search"], dict)
        assert isinstance(report["criteria"], list)

    def test_applies_revision_exclusion_filters(self, db: Session):
        search = _make_search(db, code="INQ-EXCLUDE-1")
        keep = self._make_evidence(db, search, source="keep")
        drop = self._make_evidence(db, search, source="drop")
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
        db.add_all([result_keep, result_drop])
        db.flush()

        report = preparar_dados_para_relatorio(
            db,
            search.id,
            excluded_evidence_ids=[drop.id],
            excluded_result_ids=[result_drop.id],
        )

        assert [item["id"] for item in report["evidences"]] == [keep.id]
        assert [item["id"] for item in report["sources"]] == [result_keep.id]

    def test_unknown_search_raises(self, db: Session):
        with pytest.raises(UnknownSearchError):
            preparar_dados_para_relatorio(db, 9999)

    def test_inquiry_payload_carries_code_and_classification(self, db: Session):
        # Issue #17 — the cover-page section reads inquiry code + classification.
        inquiry = Inquiry(code="INQ-COVER-1", classification="RESTRICTED")
        db.add(inquiry)
        db.flush()
        search = Search(inquiry_id=inquiry.id, query="*")
        db.add(search)
        db.flush()

        report = preparar_dados_para_relatorio(db, search.id)
        assert report["inquiry"] == {
            "id": inquiry.id,
            "code": "INQ-COVER-1",
            "classification": "RESTRICTED",
            "responsible_agent_id": None,
        }

    def test_agent_payload_resolves_search_creator(self, db: Session):
        agent = _make_user(db, email="creator@example.com")
        inquiry = Inquiry(code="INQ-AGENT-1")
        db.add(inquiry)
        db.flush()
        search = Search(inquiry_id=inquiry.id, query="*", created_by=agent.id)
        db.add(search)
        db.flush()

        report = preparar_dados_para_relatorio(db, search.id)
        assert report["agent"] == {"id": agent.id, "name": agent.name, "role": "SUPERVISOR"}

    def test_agent_payload_is_none_when_search_has_no_creator(self, db: Session):
        # The renderer must handle CLI / system-triggered searches that
        # have no ``created_by`` user (e.g. scheduled jobs).
        search = _make_search(db, code="INQ-NO-AGENT")
        report = preparar_dados_para_relatorio(db, search.id)
        assert report["agent"] is None

    def test_includes_evidence_chain_of_custody_fields(self, db: Session):
        # Issue #17 — the chain-of-custody appendix needs TSA + collector
        # data. The aggregator must surface them flat in the evidences list.
        search = _make_search(db, code="INQ-COC-1")
        collector = _make_user(db, email="collector@example.com")
        ev = Evidence(
            search_id=search.id,
            collected_by=collector.id,
            source="receita",
            source_url="https://example.test/receita",
            storage_path=f"buscas/{search.id}/receita",
            sha256="1" * 64,
            content_type="application/pdf",
            tsa_token="TSA-TOKEN-BASE64",
            tsa_cert_serial="DEADBEEF",
            tsa_cert_issuer="CN=ICP-Brasil TSA",
            verification_status="VALID",
            read_only=True,
        )
        db.add(ev)
        db.flush()

        report = preparar_dados_para_relatorio(db, search.id)
        assert len(report["evidences"]) == 1
        evidence_dict = report["evidences"][0]
        assert evidence_dict["sha256"] == "1" * 64
        assert evidence_dict["tsa_token"] == "TSA-TOKEN-BASE64"
        assert evidence_dict["tsa_cert_serial"] == "DEADBEEF"
        assert evidence_dict["tsa_cert_issuer"] == "CN=ICP-Brasil TSA"
        assert evidence_dict["verification_status"] == "VALID"
        assert evidence_dict["collector_name"] == collector.name
        assert evidence_dict["collected_by"] == collector.id

    def test_persons_includes_contributing_sources(self, db: Session):
        # Issue #17 / RF06 — the link-inference section uses the same
        # ``sources`` field already exposed by ``GET /api/searches/{id}/results``.
        from database.models import Person  # noqa: PLC0415

        search = _make_search(db, code="INQ-PERSONS-1")
        person = Person(
            search_id=search.id,
            full_name_normalized="alice silva",
            name_dedup_key="name:alice silva",
            extras={"_sources": ["dodf", "jusbrasil"]},
            confidence_score=0.85,
        )
        db.add(person)
        db.flush()

        report = preparar_dados_para_relatorio(db, search.id)
        assert len(report["persons"]) == 1
        assert sorted(report["persons"][0]["sources"]) == ["dodf", "jusbrasil"]

    def test_sources_payload_groups_by_collection_result(self, db: Session):
        # Issue #17 — per-source PDF section iterates ``sources`` from
        # the CollectionResult × Source projection.
        from datetime import datetime  # noqa: PLC0415

        from database.models import CollectionResult, Source  # noqa: PLC0415

        search = _make_search(db, code="INQ-SOURCES-1")
        source = Source(name="receita", type="public_api")
        db.add(source)
        db.flush()
        cr = CollectionResult(
            search_id=search.id,
            source_id=source.id,
            status="success",
            content_hash="0" * 64,
            collected_at=datetime.now(UTC),
        )
        db.add(cr)
        db.flush()

        report = preparar_dados_para_relatorio(db, search.id)
        assert report["sources"] == [{"id": source.id, "name": "receita", "status": "success"}]
        assert report["source_results"] == [
            {
                "id": cr.id,
                "source": "receita",
                "status": "success",
                "raw_data": {},
                "content_hash": "0" * 64,
                "size_bytes": 0,
                "source_name": "receita",
                "title": "receita",
                "person_ids": [],
                "collected_at": cr.collected_at,
            }
        ]
        assert report["collection_results"] == report["source_results"]

    def test_collection_results_include_person_ids_without_duplicating_raw_data(self, db: Session):
        search = _make_search(db, code="INQ-COLLECTION-PERSONS")
        person = Person(
            search_id=search.id,
            full_name_normalized="Joao Silva",
            name_dedup_key="joao-silva",
            confidence_score=0.91,
        )
        evidence = Evidence(
            search_id=search.id,
            source="receita",
            source_url="https://example.test/receita",
            storage_path=f"buscas/{search.id}/receita",
            sha256="9" * 64,
            content_type="application/pdf",
            read_only=True,
        )
        db.add_all([person, evidence])
        db.flush()
        db.add(EvidencePerson(evidence_id=evidence.id, person_id=person.id, weight=0.91))
        result = CollectionResult(
            search_id=search.id,
            source_id=None,
            status="success",
            raw_data={"name": "Joao Silva"},
            content_hash=evidence.sha256,
            collected_at=datetime.now(UTC),
        )
        db.add(result)
        db.flush()

        report = preparar_dados_para_relatorio(db, search.id)
        assert len(report["collection_results"]) == 1
        item = report["collection_results"][0]
        assert item["raw_data"] == {"name": "Joao Silva"}
        assert "technical_data" not in item
        assert item["person_ids"] == [person.id]


@pytest.mark.unit
class TestCanViewDossier:
    """Pure-function RBAC matrix for :func:`can_view_dossier` (#163).

    Pinning each branch here makes a future scope refactor fail fast,
    independently of the FastAPI plumbing exercised in the router tests.
    """

    def test_administrator_sees_everything(self):
        assert can_view_dossier(
            requester_role="ADMINISTRATOR",
            requester_id=1,
            requester_team_id=None,
            owner_id=999,
            owner_team_id=42,
        )

    def test_investigator_sees_own(self):
        assert can_view_dossier(
            requester_role="INVESTIGATOR",
            requester_id=7,
            requester_team_id=None,
            owner_id=7,
            owner_team_id=None,
        )

    def test_investigator_blocked_from_others(self):
        assert not can_view_dossier(
            requester_role="INVESTIGATOR",
            requester_id=7,
            requester_team_id=42,
            owner_id=8,
            owner_team_id=42,
        )

    def test_supervisor_sees_same_team(self):
        assert can_view_dossier(
            requester_role="SUPERVISOR",
            requester_id=1,
            requester_team_id=42,
            owner_id=2,
            owner_team_id=42,
        )

    def test_supervisor_blocked_across_teams(self):
        assert not can_view_dossier(
            requester_role="SUPERVISOR",
            requester_id=1,
            requester_team_id=42,
            owner_id=2,
            owner_team_id=99,
        )

    def test_supervisor_with_no_team_sees_only_own(self):
        # Defensive default: an un-team'd supervisor never matches a
        # cross-account row, even when the row's owner is also un-team'd.
        assert can_view_dossier(
            requester_role="SUPERVISOR",
            requester_id=1,
            requester_team_id=None,
            owner_id=1,
            owner_team_id=None,
        )
        assert not can_view_dossier(
            requester_role="SUPERVISOR",
            requester_id=1,
            requester_team_id=None,
            owner_id=2,
            owner_team_id=None,
        )
