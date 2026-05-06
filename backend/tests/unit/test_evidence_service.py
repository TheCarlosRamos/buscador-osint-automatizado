"""Unit tests for :mod:`src.evidence.service` (issue #69 PR B / closes #57)."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import AuditLog, Evidence, Inquiry, Search, User
from src.evidence import service as evidence_service
from src.evidence.service import (
    EvidenceServiceError,
    StorageReadError,
    UnknownEvidenceError,
    amend_evidence,
    verify_evidence,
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


def _make_user(db: Session, *, email: str = "verifier@example.com") -> User:
    user = User(
        name="Verifier",
        email=email,
        password_hash="placeholder",
        role="INVESTIGATOR",
        status="active",
    )
    db.add(user)
    db.flush()
    return user


def _make_search(db: Session) -> Search:
    inquiry = Inquiry(code="INQ-EV-1")
    db.add(inquiry)
    db.flush()
    search = Search(inquiry_id=inquiry.id, query="example")
    db.add(search)
    db.flush()
    return search


def _make_evidence(
    db: Session, search: Search, *, sha256: str, storage_path: str = "buscas/1/evidencias/x.bin"
) -> Evidence:
    ev = Evidence(
        search_id=search.id,
        source="X",
        source_url="https://example.test/x",
        storage_path=storage_path,
        sha256=sha256,
        content_type="application/pdf",
        tsa_token="BASE64TSR=",
        read_only=True,
    )
    db.add(ev)
    db.flush()
    return ev


@pytest.mark.unit
class TestVerifyEvidence:
    def test_returns_valid_when_hashes_match(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        bytes_on_disk = b"chain-of-custody-bytes"
        sha = hashlib.sha256(bytes_on_disk).hexdigest()
        ev = _make_evidence(db, search, sha256=sha)

        monkeypatch.setattr(evidence_service, "verify_and_get_evidencia", lambda _path: bytes_on_disk)
        verdict = verify_evidence(db, ev.id)
        assert verdict == "VALID"
        # Verdict persists on the row so future reads see the latest state.
        db.refresh(ev)
        assert ev.verification_status == "VALID"

    def test_returns_tampered_when_bytes_mutated(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        original = b"original-bytes"
        ev = _make_evidence(db, search, sha256=hashlib.sha256(original).hexdigest())

        # Storage returns a different blob — tampered scenario.
        monkeypatch.setattr(evidence_service, "verify_and_get_evidencia", lambda _path: b"mutated")
        verdict = verify_evidence(db, ev.id)
        assert verdict == "TAMPERED"
        db.refresh(ev)
        assert ev.verification_status == "TAMPERED"

    def test_audit_row_records_both_hashes(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        original = b"abc"
        ev = _make_evidence(db, search, sha256=hashlib.sha256(original).hexdigest())

        monkeypatch.setattr(evidence_service, "verify_and_get_evidencia", lambda _path: b"abc")
        verify_evidence(db, ev.id)

        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "evidence.verify")).scalars())
        assert len(rows) == 1
        assert rows[0].entity_type == "evidences"
        assert rows[0].evidence_id == ev.id
        # Both hashes are in the trail so a forensic reviewer can replay
        # the verification timeline.
        assert rows[0].payload["stored_sha256"] == ev.sha256
        assert rows[0].payload["recomputed_sha256"] == hashlib.sha256(b"abc").hexdigest()
        assert rows[0].payload["verdict"] == "VALID"

    def test_audit_recorded_for_tampered_too(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        """A tampered verdict is the most important one to audit-log — pin it."""
        search = _make_search(db)
        ev = _make_evidence(db, search, sha256="0" * 64)
        monkeypatch.setattr(evidence_service, "verify_and_get_evidencia", lambda _path: b"different")

        verify_evidence(db, ev.id)

        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "evidence.verify")).scalars())
        assert rows[0].payload["verdict"] == "TAMPERED"

    def test_unknown_evidence_raises(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        # Storage must NOT be called for an unknown id.
        monkeypatch.setattr(
            evidence_service,
            "verify_and_get_evidencia",
            lambda _path: pytest.fail("storage should not be called"),
        )
        with pytest.raises(UnknownEvidenceError):
            verify_evidence(db, 9999)

    def test_publishes_verdict_when_publisher_provided(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        """SSE subscribers see the verify result (#18). The verdict is a
        chain-of-custody signal — the dossier UI must surface it
        immediately rather than waiting for the audit log to sync."""
        search = _make_search(db)
        bytes_on_disk = b"hello"
        ev = _make_evidence(db, search, sha256=hashlib.sha256(bytes_on_disk).hexdigest())

        monkeypatch.setattr(evidence_service, "verify_and_get_evidencia", lambda _path: bytes_on_disk)

        class _RecordingPublisher:
            def __init__(self) -> None:
                self.calls: list[dict] = []

            def publish_json(self, topic, payload, key=None):
                self.calls.append({"topic": topic, "payload": payload})

        publisher = _RecordingPublisher()
        verdict = verify_evidence(db, ev.id, publisher=publisher)  # type: ignore[arg-type]

        assert verdict == "VALID"
        assert len(publisher.calls) == 1
        payload = publisher.calls[0]["payload"]
        assert payload["event_type"] == "DOSSIER_GENERATION_PROGRESS"
        assert payload["details"]["stage"] == "evidence_verified"
        assert payload["details"]["verdict"] == "VALID"
        assert payload["details"]["evidence_id"] == ev.id

    def test_storage_error_distinguishable_from_tampered(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        ev = _make_evidence(db, search, sha256="0" * 64)

        def fail(_path: str) -> bytes:
            raise OSError("MinIO connection refused")

        monkeypatch.setattr(evidence_service, "verify_and_get_evidencia", fail)
        with pytest.raises(StorageReadError):
            verify_evidence(db, ev.id)
        # Verification status is NOT written when storage couldn't be read —
        # don't slander an evidence row that might be perfectly intact.
        db.refresh(ev)
        assert ev.verification_status is None


@pytest.mark.unit
class TestAmendEvidence:
    def test_creates_new_row_with_parent_link(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        user = _make_user(db)
        parent = _make_evidence(db, search, sha256="0" * 64)

        monkeypatch.setattr(
            evidence_service,
            "fazer_upload_evidencia",
            lambda id_busca, nome, arquivo_bytes: {
                "caminho_storage": f"buscas/{id_busca}/evidencias/amendment-{nome}",
                "hash": hashlib.sha256(arquivo_bytes).hexdigest(),
                "tsa_token": "BASE64NEWTSR=",
            },
        )

        amendment = amend_evidence(
            db,
            parent_evidence_id=parent.id,
            id_coletado_por=user.id,
            arquivo_bytes=b"new-document",
            metadados={
                "source": "FollowUp",
                "source_url": "https://example.test/followup",
                "content_type": "application/pdf",
                "nome_arquivo": "follow.pdf",
            },
        )

        assert amendment.id != parent.id
        assert amendment.parent_evidence_id == parent.id
        assert amendment.search_id == parent.search_id
        # New TSA token + hash, not inherited from the parent.
        assert amendment.sha256 == hashlib.sha256(b"new-document").hexdigest()
        assert amendment.tsa_token == "BASE64NEWTSR="

    def test_does_not_mutate_parent(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        """The whole point of #69 §5: original bytes + hash + TSR are immutable.
        If a future regression mutates the parent, this test breaks loudly."""
        search = _make_search(db)
        user = _make_user(db, email="immutable@example.com")
        parent = _make_evidence(db, search, sha256="abcd" * 16)
        parent_snapshot = {
            "sha256": parent.sha256,
            "tsa_token": parent.tsa_token,
            "storage_path": parent.storage_path,
            "read_only": parent.read_only,
            "parent_evidence_id": parent.parent_evidence_id,
        }

        monkeypatch.setattr(
            evidence_service,
            "fazer_upload_evidencia",
            lambda id_busca, nome, arquivo_bytes: {
                "caminho_storage": "amend/path",
                "hash": "ff" * 32,
                "tsa_token": "BASE64NEWTSR=",
            },
        )

        amend_evidence(
            db,
            parent_evidence_id=parent.id,
            id_coletado_por=user.id,
            arquivo_bytes=b"xx",
            metadados={
                "source": "x",
                "source_url": "x",
                "content_type": "x",
                "nome_arquivo": "x.bin",
            },
        )

        db.refresh(parent)
        assert parent.sha256 == parent_snapshot["sha256"]
        assert parent.tsa_token == parent_snapshot["tsa_token"]
        assert parent.storage_path == parent_snapshot["storage_path"]
        assert parent.read_only == parent_snapshot["read_only"]
        assert parent.parent_evidence_id == parent_snapshot["parent_evidence_id"]

    def test_audit_row_links_amendment_to_parent(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        user = _make_user(db, email="amend-audit@example.com")
        parent = _make_evidence(db, search, sha256="0" * 64)
        monkeypatch.setattr(
            evidence_service,
            "fazer_upload_evidencia",
            lambda id_busca, nome, arquivo_bytes: {
                "caminho_storage": "p",
                "hash": hashlib.sha256(arquivo_bytes).hexdigest(),
                "tsa_token": "T",
            },
        )

        amendment = amend_evidence(
            db,
            parent_evidence_id=parent.id,
            id_coletado_por=user.id,
            arquivo_bytes=b"x",
            metadados={
                "source": "x",
                "source_url": "x",
                "content_type": "x",
                "nome_arquivo": "x.bin",
            },
        )

        rows = list(db.execute(select(AuditLog).where(AuditLog.action == "evidence.amend")).scalars())
        assert len(rows) == 1
        assert rows[0].evidence_id == amendment.id
        assert rows[0].payload["parent_evidence_id"] == parent.id
        assert rows[0].actor == f"user:{user.id}"

    def test_unknown_parent_raises_without_uploading(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        # Upload mock fails loudly if reached.
        monkeypatch.setattr(
            evidence_service,
            "fazer_upload_evidencia",
            lambda *a, **kw: pytest.fail("upload should not be called"),
        )
        with pytest.raises(UnknownEvidenceError):
            amend_evidence(
                db,
                parent_evidence_id=9999,
                id_coletado_por=1,
                arquivo_bytes=b"x",
                metadados={
                    "source": "x",
                    "source_url": "x",
                    "content_type": "x",
                    "nome_arquivo": "x.bin",
                },
            )

    def test_missing_metadata_raises_without_uploading(self, db: Session, monkeypatch: pytest.MonkeyPatch):
        search = _make_search(db)
        user = _make_user(db, email="strict@example.com")
        parent = _make_evidence(db, search, sha256="0" * 64)

        monkeypatch.setattr(
            evidence_service,
            "fazer_upload_evidencia",
            lambda *a, **kw: pytest.fail("upload should not be called"),
        )
        with pytest.raises(EvidenceServiceError, match="missing required keys"):
            amend_evidence(
                db,
                parent_evidence_id=parent.id,
                id_coletado_por=user.id,
                arquivo_bytes=b"x",
                metadados={"source": "X"},  # missing the rest
            )
