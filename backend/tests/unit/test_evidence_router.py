"""Unit tests for :mod:`src.evidence.router` (issue #69 PR B / closes #57).

Mounts :func:`create_app` against an in-memory SQLite DB and overrides
the auth + DB dependencies so the endpoint can be exercised without
running through the full JWT flow. No external services are touched —
``get_s3_client`` and ``timestamp_signature`` get mocked at the storage
boundary.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import src.evidence.service as evidence_service
from database.connection import Base
from database.models import Evidence, Inquiry, Search, User
from src.auth.dependencies import get_current_user, get_db
from src.main import create_app


@pytest.fixture
def app_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, sessionmaker, User]]:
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

    # Seed an investigator the auth override can hand back.
    seed_session = SessionLocal()
    investigator = User(
        name="Verifier",
        email="verifier@example.com",
        password_hash="placeholder",
        role="INVESTIGATOR",
        status="active",
    )
    seed_session.add(investigator)
    seed_session.commit()
    seed_session.refresh(investigator)
    seed_session.close()

    def _override_current_user() -> User:
        # Re-resolve from the active session to dodge SQLAlchemy detached-instance issues.
        s = SessionLocal()
        try:
            return s.get(User, investigator.id)
        finally:
            s.close()

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_current_user

    client = TestClient(app)
    try:
        yield client, SessionLocal, investigator
    finally:
        client.close()
        engine.dispose()


def _seed_evidence(session_factory: sessionmaker, *, sha256: str) -> int:
    """Insert a Search + Evidence and return the evidence id."""
    s = session_factory()
    try:
        inquiry = Inquiry(code="INQ-VR-1")
        s.add(inquiry)
        s.flush()
        search = Search(inquiry_id=inquiry.id, query="example")
        s.add(search)
        s.flush()
        ev = Evidence(
            search_id=search.id,
            source="X",
            source_url="https://example.test/x",
            storage_path="buscas/1/evidencias/x.bin",
            sha256=sha256,
            content_type="application/pdf",
            tsa_token="BASE64TSR=",
            read_only=True,
        )
        s.add(ev)
        s.commit()
        return ev.id
    finally:
        s.close()


@pytest.mark.unit
class TestVerifyEvidenceEndpoint:
    def test_returns_200_with_valid_for_matching_hash(self, app_client, monkeypatch: pytest.MonkeyPatch):
        client, SessionLocal, _ = app_client
        bytes_on_disk = b"chain-of-custody-bytes"
        sha = hashlib.sha256(bytes_on_disk).hexdigest()
        evidence_id = _seed_evidence(SessionLocal, sha256=sha)
        monkeypatch.setattr(evidence_service, "verify_and_get_evidencia", lambda _path: bytes_on_disk)

        response = client.get(f"/api/evidence/{evidence_id}/verify")
        assert response.status_code == 200
        body = response.json()
        assert body["evidence_id"] == evidence_id
        assert body["result"] == "VALID"
        assert "verified_at" in body

    def test_returns_200_with_tampered_for_mutated_bytes(self, app_client, monkeypatch: pytest.MonkeyPatch):
        client, SessionLocal, _ = app_client
        evidence_id = _seed_evidence(SessionLocal, sha256="0" * 64)
        monkeypatch.setattr(evidence_service, "verify_and_get_evidencia", lambda _path: b"different")

        response = client.get(f"/api/evidence/{evidence_id}/verify")
        assert response.status_code == 200
        assert response.json()["result"] == "TAMPERED"

    def test_returns_404_for_unknown_evidence(self, app_client):
        client, _, _ = app_client
        response = client.get("/api/evidence/9999/verify")
        assert response.status_code == 404

    def test_returns_503_when_storage_read_fails(self, app_client, monkeypatch: pytest.MonkeyPatch):
        client, SessionLocal, _ = app_client
        evidence_id = _seed_evidence(SessionLocal, sha256="0" * 64)

        def fail(_path: str) -> bytes:
            raise OSError("MinIO connection refused")

        monkeypatch.setattr(evidence_service, "verify_and_get_evidencia", fail)
        response = client.get(f"/api/evidence/{evidence_id}/verify")
        assert response.status_code == 503

    def test_returns_401_without_authentication(self, app_client):
        """No bearer token → 401 from ``get_current_user`` before the route
        handler runs. The auth dependency is what blocks unauthorised
        callers; we drop the test override to exercise the real path."""
        from src.auth.dependencies import get_current_user as gcu

        client, _, _ = app_client
        # Drop the test override → real ``get_current_user`` runs and
        # raises 401 because no Authorization header was sent.
        client.app.dependency_overrides.pop(gcu, None)

        response = client.get("/api/evidence/1/verify")
        assert response.status_code == 401
