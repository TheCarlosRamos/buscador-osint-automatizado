"""Unit tests for :mod:`src.collection.service` (issue #73)."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import (
    AuditLog,
    CollectionResult,
    Evidence,
    Inquiry,
    Search,
    User,
)
from src.collection import service as collection_service
from src.collection.service import (
    ColetaError,
    EvidenceError,
    UnknownEvidenceError,
    UnknownTemporaryResultError,
    consolidar_resultado,
    create_evidencia,
    persist_evidencia,
    registrar_falha_coleta,
    save_resultado_temporario,
    update_status_evidencia,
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


def _make_user(db: Session, *, email: str = "collector@example.com") -> User:
    user = User(
        name="Collector",
        email=email,
        password_hash="placeholder",
        role="INVESTIGATOR",
        status="active",
    )
    db.add(user)
    db.flush()
    return user


def _make_search(db: Session) -> Search:
    inquiry = Inquiry(code="INQ-CO-1")
    db.add(inquiry)
    db.flush()
    search = Search(inquiry_id=inquiry.id, query="example")
    db.add(search)
    db.flush()
    return search


def _make_durable_result(db: Session, search: Search) -> CollectionResult:
    """A consolidated collection_results row, ready for evidence attachment."""
    durable = CollectionResult(
        search_id=search.id,
        source_id=None,  # FONTE table deferred to #105
        status="consolidated",
        raw_data={"foo": "bar"},
        size_bytes=10,
        content_hash="0" * 64,
        attempts=1,
        collected_at=datetime.now(UTC),
    )
    db.add(durable)
    db.flush()
    return durable


@pytest.mark.unit
class TestSaveResultadoTemporario:
    def test_persists_with_pending_status_and_first_attempt(self, db: Session):
        search = _make_search(db)
        row = save_resultado_temporario(
            db,
            id_busca=search.id,
            id_fonte=42,
            dados_brutos={"hello": "world"},
        )
        assert row.id is not None
        assert row.status == "pending"
        assert row.attempts == 1
        assert row.raw_data == {"hello": "world"}
        assert row.search_id == search.id
        assert row.source_id == 42
        # Default 30-day retention window — the DB column is NOT NULL so a
        # missing value would have raised before reaching this assertion.
        assert row.expires_at > datetime.now(UTC) + timedelta(days=29)

    def test_writes_audit_row(self, db: Session):
        search = _make_search(db)
        save_resultado_temporario(db, id_busca=search.id, id_fonte=1, dados_brutos={})
        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "collection.save_temporary")).scalars())
        assert len(rows) == 1
        assert rows[0].entity_type == "temporary_collection_results"
        assert rows[0].payload["search_id"] == search.id


@pytest.mark.unit
class TestRegistrarFalhaColeta:
    def test_increments_attempts_and_records_error(self, db: Session):
        search = _make_search(db)
        temp = save_resultado_temporario(db, id_busca=search.id, id_fonte=1, dados_brutos={})
        assert temp.attempts == 1

        updated = registrar_falha_coleta(db, temp.id, "HTTP 503 from upstream")
        assert updated.attempts == 2
        assert updated.last_error == "HTTP 503 from upstream"
        # Status is left untouched so the row stays eligible for retry.
        assert updated.status == "pending"

        updated_again = registrar_falha_coleta(db, temp.id, "timeout")
        assert updated_again.attempts == 3
        assert updated_again.last_error == "timeout"

    def test_unknown_id_raises(self, db: Session):
        with pytest.raises(UnknownTemporaryResultError):
            registrar_falha_coleta(db, 9999, "any")


@pytest.mark.unit
class TestConsolidarResultado:
    def test_promotes_temporary_to_durable_and_marks_consolidated(self, db: Session):
        search = _make_search(db)
        temp = save_resultado_temporario(db, id_busca=search.id, id_fonte=42, dados_brutos={"k": "v"})

        durable = consolidar_resultado(db, temp.id)
        assert isinstance(durable, CollectionResult)
        assert durable.search_id == search.id
        assert durable.source_id == 42
        assert durable.raw_data == {"k": "v"}
        assert durable.status == "consolidated"
        # Hash derived from canonical JSON when temp.content_hash was missing.
        assert len(durable.content_hash) == 64

        # Source row flipped to consolidated so the pruner skips it.
        db.refresh(temp)
        assert temp.status == "consolidated"

    def test_unknown_id_raises(self, db: Session):
        with pytest.raises(UnknownTemporaryResultError):
            consolidar_resultado(db, 9999)


@pytest.mark.unit
class TestCreateEvidencia:
    def test_hashes_before_upload_and_persists(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        durable = _make_durable_result(db, search)
        user = _make_user(db)

        arquivo = b"binary-evidence-bytes"
        expected_sha = hashlib.sha256(arquivo).hexdigest()

        seen: dict[str, object] = {}

        def fake_upload(id_busca: int, nome_arquivo: str, arquivo_bytes: bytes) -> dict:
            # The upload sees the SAME bytes the caller hashed — pin both
            # the bytes identity and the hash to detect any future regression
            # where the service mutates the buffer between hash and upload.
            # Storage now (per #69) computes the hash and the TSA token; the
            # caller persists both directly.
            sha = hashlib.sha256(arquivo_bytes).hexdigest()
            seen["id_busca"] = id_busca
            seen["nome_arquivo"] = nome_arquivo
            seen["sha256_at_upload"] = sha
            return {
                "caminho_storage": f"buscas/{id_busca}/evidencias/{nome_arquivo}",
                "hash": sha,
                "tsa_token": "BASE64TSR=",
            }

        monkeypatch.setattr(collection_service, "fazer_upload_evidencia", fake_upload)

        evidence = create_evidencia(
            db,
            id_resultado=durable.id,
            id_coletado_por=user.id,
            arquivo_bytes=arquivo,
            metadados={
                "source": "Receita Federal",
                "source_url": "https://example.gov/cpf/123",
                "content_type": "application/pdf",
                "nome_arquivo": "receita.pdf",
            },
        )

        assert evidence.id is not None
        assert evidence.sha256 == expected_sha
        assert evidence.search_id == search.id
        assert evidence.collected_by == user.id
        # #69 wired the TSA in via storage; the slot is now populated.
        assert evidence.tsa_token == "BASE64TSR="
        assert evidence.read_only is True
        assert evidence.storage_path.endswith("receita.pdf")
        # Hash that crossed the upload boundary matches what we persisted.
        assert seen["sha256_at_upload"] == expected_sha
        assert seen["id_busca"] == search.id

    def test_unknown_collection_result_raises(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        # Upload mock should not be called — fail loudly if it is.
        monkeypatch.setattr(
            collection_service,
            "fazer_upload_evidencia",
            lambda *a, **kw: pytest.fail("upload should not be called"),
        )

        with pytest.raises(EvidenceError):
            create_evidencia(
                db,
                id_resultado=9999,
                id_coletado_por=1,
                arquivo_bytes=b"x",
                metadados={
                    "source": "X",
                    "source_url": "x",
                    "content_type": "x",
                    "nome_arquivo": "x",
                },
            )

    def test_missing_metadata_raises_before_upload(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        durable = _make_durable_result(db, search)
        user = _make_user(db, email="strict@example.com")

        monkeypatch.setattr(
            collection_service,
            "fazer_upload_evidencia",
            lambda *a, **kw: pytest.fail("upload should not be called"),
        )

        with pytest.raises(EvidenceError, match="missing required keys"):
            create_evidencia(
                db,
                id_resultado=durable.id,
                id_coletado_por=user.id,
                arquivo_bytes=b"x",
                metadados={"source": "X"},
            )

    def test_publishes_progress_event_when_publisher_provided(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        """SSE subscribers see ``evidence_captured`` progress events (#18)."""
        search = _make_search(db)
        durable = _make_durable_result(db, search)
        user = _make_user(db, email="pub@example.com")
        monkeypatch.setattr(
            collection_service,
            "fazer_upload_evidencia",
            lambda id_busca, nome, arquivo_bytes: {
                "caminho_storage": "p",
                "hash": hashlib.sha256(arquivo_bytes).hexdigest(),
                "tsa_token": "T",
            },
        )

        class _RecordingPublisher:
            def __init__(self) -> None:
                self.calls: list[dict] = []

            def publish_json(self, topic, payload, key=None):
                self.calls.append({"topic": topic, "payload": payload})

        publisher = _RecordingPublisher()
        evidence = create_evidencia(
            db,
            id_resultado=durable.id,
            id_coletado_por=user.id,
            arquivo_bytes=b"abc",
            metadados={
                "source": "X",
                "source_url": "x",
                "content_type": "text/plain",
                "nome_arquivo": "x.txt",
            },
            publisher=publisher,  # type: ignore[arg-type]
        )

        assert len(publisher.calls) == 1
        payload = publisher.calls[0]["payload"]
        assert payload["event_type"] == "DOSSIER_GENERATION_PROGRESS"
        assert payload["search_id"] == str(search.id)
        assert payload["details"]["stage"] == "evidence_captured"
        assert payload["details"]["evidence_id"] == evidence.id

    def test_audit_row_carries_sha_and_evidence_id(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        durable = _make_durable_result(db, search)
        user = _make_user(db, email="audited-evidence@example.com")
        monkeypatch.setattr(
            collection_service,
            "fazer_upload_evidencia",
            lambda id_busca, nome, arquivo_bytes, **kw: {
                "caminho_storage": "path",
                "hash": hashlib.sha256(arquivo_bytes).hexdigest(),
                "tsa_token": "BASE64TSR=",
            },
        )

        ev = create_evidencia(
            db,
            id_resultado=durable.id,
            id_coletado_por=user.id,
            arquivo_bytes=b"abc",
            metadados={
                "source": "X",
                "source_url": "x",
                "content_type": "text/plain",
                "nome_arquivo": "x.txt",
            },
        )
        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "evidence.create")).scalars())
        assert len(rows) == 1
        assert rows[0].evidence_id == ev.id
        assert rows[0].payload["sha256"] == ev.sha256


@pytest.mark.unit
class TestUpdateStatusEvidencia:
    def _make_evidence(self, db: Session) -> Evidence:
        search = _make_search(db)
        ev = Evidence(
            search_id=search.id,
            source="X",
            source_url="x",
            storage_path="x",
            sha256="0" * 64,
            content_type="text/plain",
            read_only=True,
        )
        db.add(ev)
        db.flush()
        return ev

    def test_consolidada_marks_verified_valid(self, db: Session):
        ev = self._make_evidence(db)
        updated = update_status_evidencia(db, ev.id, "CONSOLIDADA")
        assert updated.verification_status == "VALID"

    def test_em_analise_marks_unverified(self, db: Session):
        ev = self._make_evidence(db)
        updated = update_status_evidencia(db, ev.id, "EM_ANALISE")
        assert updated.verification_status == "UNVERIFIED"

    def test_descartada_marks_tampered(self, db: Session):
        ev = self._make_evidence(db)
        updated = update_status_evidencia(db, ev.id, "DESCARTADA")
        assert updated.verification_status == "TAMPERED"

    def test_aguardando_assinatura_keeps_null(self, db: Session):
        ev = self._make_evidence(db)
        updated = update_status_evidencia(db, ev.id, "AGUARDANDO_ASSINATURA")
        assert updated.verification_status is None

    def test_unknown_status_raises(self, db: Session):
        ev = self._make_evidence(db)
        with pytest.raises(EvidenceError):
            update_status_evidencia(db, ev.id, "INVENTED")

    def test_unknown_evidence_raises(self, db: Session):
        with pytest.raises(UnknownEvidenceError):
            update_status_evidencia(db, 9999, "CONSOLIDADA")

    def test_audit_row_carries_status_label_and_verification(self, db: Session):
        ev = self._make_evidence(db)
        update_status_evidencia(db, ev.id, "EM_ANALISE")
        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "evidence.update_status")).scalars())
        assert len(rows) == 1
        assert rows[0].evidence_id == ev.id
        assert rows[0].payload["status_label"] == "EM_ANALISE"
        assert rows[0].payload["verification_status_from"] is None
        assert rows[0].payload["verification_status_to"] == "UNVERIFIED"


@pytest.mark.unit
class TestColetaErrorHierarchy:
    def test_all_subclass_value_error(self):
        # Existing callers with broad ``except ValueError`` keep working.
        for cls in (
            ColetaError,
            UnknownTemporaryResultError,
            EvidenceError,
            UnknownEvidenceError,
        ):
            assert issubclass(cls, ValueError)


@pytest.mark.unit
class TestPersistEvidencia:
    """Issue #152: per-evidence audit row + progress event for ETL-captured
    evidence, so :func:`audit.service.get_history_by_evidence` returns the
    captured row instead of an empty list."""

    def _persist_minimal(
        self, db: Session, search: Search, *, actor: str | None = None, user_id: int | None = None, publisher=None
    ) -> Evidence:
        return persist_evidencia(
            db,
            search_id=search.id,
            source="dodf",
            source_url="https://example.test/dodf/1",
            content_type="image/png",
            storage_path=f"buscas/{search.id}/evidencias/abc.png",
            sha256="a" * 64,
            size_bytes=42,
            tsa_token="BASE64TSR=",
            actor=actor,
            user_id=user_id,
            publisher=publisher,
        )

    def test_persists_row_with_collected_by_from_user_id(self, db: Session) -> None:
        search = _make_search(db)
        user = _make_user(db)

        ev = self._persist_minimal(db, search, user_id=user.id)

        assert ev.id is not None
        assert ev.search_id == search.id
        assert ev.collected_by == user.id
        assert ev.sha256 == "a" * 64
        assert ev.read_only is True

    def test_writes_audit_row_with_indexed_evidence_id(self, db: Session) -> None:
        # The point of #152: ``evidence_id`` (the indexed FK column added
        # by migration 0009) must be populated so get_history_by_evidence
        # can find the row.
        search = _make_search(db)

        ev = self._persist_minimal(db, search, actor="system:etl")

        rows = db.execute(select(AuditLog).where(AuditLog.action == "evidence.create")).scalars().all()
        assert len(rows) == 1
        audit = rows[0]
        assert audit.evidence_id == ev.id
        assert audit.entity_type == "evidences"
        assert audit.entity_id == str(ev.id)
        assert audit.actor == "system:etl"
        assert audit.payload["search_id"] == search.id
        assert audit.payload["sha256"] == "a" * 64

    def test_get_history_by_evidence_returns_persisted_row(self, db: Session) -> None:
        # Round-trip the chain-of-custody contract that #152 unblocks.
        from src.audit.service import get_history_by_evidence

        search = _make_search(db)
        ev = self._persist_minimal(db, search, actor="system:etl")

        history = get_history_by_evidence(db, ev.id)

        assert len(history) == 1
        assert history[0].action == "evidence.create"
        assert history[0].evidence_id == ev.id

    def test_publishes_progress_event_with_evidence_id(self, db: Session) -> None:
        captured: list[dict] = []

        class _Pub:
            def publish_json(self, topic, payload, key=None):
                captured.append({"topic": topic, "payload": payload})

        search = _make_search(db)
        ev = self._persist_minimal(db, search, actor="system:etl", publisher=_Pub())

        progress = [c for c in captured if c["payload"]["event_type"] == "DOSSIER_GENERATION_PROGRESS"]
        assert len(progress) == 1
        details = progress[0]["payload"]["details"]
        assert details["stage"] == "evidence_captured"
        assert details["evidence_id"] == ev.id

    def test_actor_overrides_user_id_for_audit_attribution(self, db: Session) -> None:
        # If both are given, ``actor`` wins — matches record_audit's
        # contract. ETL won't normally pass user_id, but a hybrid call
        # site (e.g. supervisor-triggered re-ingest) might.
        search = _make_search(db)
        user = _make_user(db)

        self._persist_minimal(db, search, actor="system:etl", user_id=user.id)

        audit = db.execute(select(AuditLog).where(AuditLog.action == "evidence.create")).scalar_one()
        assert audit.actor == "system:etl"

    def test_carries_tsa_cert_metadata_through(self, db: Session) -> None:
        # The pre-uploaded path must surface the #68 cert columns onto
        # the row (otherwise the expiry monitor would skip ETL evidence).
        from datetime import datetime as _dt

        search = _make_search(db)
        not_after = _dt(2030, 1, 15, 12, 0, 0, tzinfo=UTC)

        ev = persist_evidencia(
            db,
            search_id=search.id,
            source="x",
            source_url="https://x",
            content_type="application/pdf",
            storage_path="x",
            sha256="b" * 64,
            size_bytes=1,
            tsa_token="t",
            tsa_cert_serial="cafe",
            tsa_cert_issuer="CN=ICP-Brasil",
            tsa_cert_not_after=not_after,
            tsa_url_used="https://tsa.example/tsr",
            actor="system:etl",
        )

        assert ev.tsa_cert_serial == "cafe"
        assert ev.tsa_cert_issuer == "CN=ICP-Brasil"
        # SQLite strips tz on round-trip; compare naive form.
        assert ev.tsa_cert_not_after.replace(tzinfo=None) == not_after.replace(tzinfo=None)
        assert ev.tsa_url_used == "https://tsa.example/tsr"
