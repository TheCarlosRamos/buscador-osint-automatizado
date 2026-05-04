"""Unit tests for the LGPD data-export service (issue #92).

In-memory SQLite — covers the state machine (processing → completed | failed),
the JSONB ``scope`` round-trip (SQLAlchemy emulates JSON on SQLite), and the
absorbing-terminal guard against duplicate-delivery overwrites.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import DataExport, User
from src.exportacao.service import (
    ExportNotFoundError,
    InvalidExportTransitionError,
    concluir_exportacao,
    registrar_erro_exportacao,
    solicitar_exportacao,
)

pytestmark = pytest.mark.unit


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


def _make_user(db: Session, *, email: str = "investigator@example.com") -> User:
    user = User(
        name="Investigator",
        email=email,
        password_hash="placeholder",
        role="INVESTIGATOR",
        status="active",
    )
    db.add(user)
    db.flush()
    return user


class TestSolicitarExportacao:
    def test_creates_processing_row(self, db: Session) -> None:
        user = _make_user(db)

        row = solicitar_exportacao(
            db,
            id_solicitante=user.id,
            escopo={"date_from": "2026-01-01", "date_to": "2026-04-01"},
        )

        assert row.id is not None
        assert row.requested_by == user.id
        assert row.subject_id is None
        assert row.status == "processing"
        assert row.scope == {"date_from": "2026-01-01", "date_to": "2026-04-01"}
        assert row.storage_path is None
        assert row.file_hash is None
        assert row.error is None

    def test_defaults_scope_to_empty_dict(self, db: Session) -> None:
        user = _make_user(db)

        row = solicitar_exportacao(db, id_solicitante=user.id)

        assert row.scope == {}

    def test_does_not_mutate_caller_dict(self, db: Session) -> None:
        user = _make_user(db)
        escopo = {"include": "everything"}

        row = solicitar_exportacao(db, id_solicitante=user.id, escopo=escopo)

        # Service must take a defensive copy: caller's dict stays unchanged.
        escopo["include"] = "tampered"
        assert row.scope == {"include": "everything"}


class TestConcluirExportacao:
    def test_transitions_to_completed(self, db: Session) -> None:
        user = _make_user(db)
        row = solicitar_exportacao(db, id_solicitante=user.id)

        before_generated = row.generated_at

        completed = concluir_exportacao(
            db,
            row.id,
            caminho_storage="s3://exports/42.zip",
            hash_arquivo="a" * 64,
        )

        assert completed.status == "completed"
        assert completed.storage_path == "s3://exports/42.zip"
        assert completed.file_hash == "a" * 64
        # generated_at must be re-stamped at completion time, not creation.
        assert completed.generated_at >= before_generated

    def test_double_complete_rejected(self, db: Session) -> None:
        user = _make_user(db)
        row = solicitar_exportacao(db, id_solicitante=user.id)
        concluir_exportacao(db, row.id, caminho_storage="s3://x.zip", hash_arquivo="b" * 64)

        with pytest.raises(InvalidExportTransitionError, match="invalid_transition"):
            concluir_exportacao(db, row.id, caminho_storage="s3://other.zip", hash_arquivo="c" * 64)

    def test_complete_after_failure_rejected(self, db: Session) -> None:
        user = _make_user(db)
        row = solicitar_exportacao(db, id_solicitante=user.id)
        registrar_erro_exportacao(db, row.id, "boom")

        with pytest.raises(InvalidExportTransitionError):
            concluir_exportacao(db, row.id, caminho_storage="s3://x.zip", hash_arquivo="d" * 64)

    def test_raises_when_id_missing(self, db: Session) -> None:
        with pytest.raises(ExportNotFoundError, match="not_found"):
            concluir_exportacao(db, 99999, caminho_storage="s3://x.zip", hash_arquivo="e" * 64)


class TestRegistrarErroExportacao:
    def test_transitions_to_failed_with_message(self, db: Session) -> None:
        user = _make_user(db)
        row = solicitar_exportacao(db, id_solicitante=user.id)

        failed = registrar_erro_exportacao(db, row.id, "S3 upload timeout after 3 retries")

        assert failed.status == "failed"
        assert failed.error == "S3 upload timeout after 3 retries"
        # storage_path / file_hash stay null on failure — chain-of-custody anchors
        # are written only on success.
        assert failed.storage_path is None
        assert failed.file_hash is None

    def test_double_fail_rejected(self, db: Session) -> None:
        user = _make_user(db)
        row = solicitar_exportacao(db, id_solicitante=user.id)
        registrar_erro_exportacao(db, row.id, "first failure")

        with pytest.raises(InvalidExportTransitionError):
            registrar_erro_exportacao(db, row.id, "second failure")

    def test_fail_after_complete_rejected(self, db: Session) -> None:
        user = _make_user(db)
        row = solicitar_exportacao(db, id_solicitante=user.id)
        concluir_exportacao(db, row.id, caminho_storage="s3://x.zip", hash_arquivo="f" * 64)

        with pytest.raises(InvalidExportTransitionError):
            registrar_erro_exportacao(db, row.id, "late failure")

    def test_scope_preserved_on_failure(self, db: Session) -> None:
        # The error column is dedicated; ``scope`` stays the original request
        # payload regardless of failure.
        user = _make_user(db)
        row = solicitar_exportacao(db, id_solicitante=user.id, escopo={"persons": [1, 2, 3]})

        registrar_erro_exportacao(db, row.id, "boom")

        refetched = db.get(DataExport, row.id)
        assert refetched is not None
        assert refetched.scope == {"persons": [1, 2, 3]}
        assert refetched.error == "boom"
