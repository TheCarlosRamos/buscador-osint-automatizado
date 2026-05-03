"""End-to-end ETL pipeline test: eager Celery + SQLite + mocked MinIO."""

from __future__ import annotations

import base64
import hashlib
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import connection as db_connection
from database.models import AuditLog, Evidence, Inquiry, Person, Search
from src.core.celery_app import app as celery_app
from src.etl.schemas import ScrapedMedia, ScraperResult


@pytest.fixture
def sqlite_session(monkeypatch):

    # SQLite doesn't honor Numeric(4, 3) well but accepts it. Use shared Base.
    engine = create_engine("sqlite:///:memory:")
    db_connection.Base.metadata.create_all(engine)
    test_session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    monkeypatch.setattr(db_connection, "SessionLocal", test_session_factory)
    # The etl_tasks module imports SessionLocal at module load — patch there too.
    import src.queue.etl_tasks as etl_tasks_mod

    monkeypatch.setattr(etl_tasks_mod, "SessionLocal", test_session_factory)

    session = test_session_factory()
    inquiry = Inquiry(code="INQ-001", status="open")
    session.add(inquiry)
    session.flush()
    search = Search(id=1, inquiry_id=inquiry.id, query="joão silva", status="running")
    session.add(search)
    session.commit()
    session.close()

    yield test_session_factory

    engine.dispose()


@pytest.fixture
def eager_celery(monkeypatch):
    prev = (
        celery_app.conf.task_always_eager,
        celery_app.conf.task_eager_propagates,
    )
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True
    yield
    celery_app.conf.task_always_eager, celery_app.conf.task_eager_propagates = prev


@pytest.fixture
def mock_minio(monkeypatch):
    uploaded: list[tuple[int, str, bytes]] = []

    def fake_upload(id_busca: int, filename: str, raw: bytes) -> dict:
        # Mirrors the post-#69 storage contract: returns
        # {caminho_storage, hash, tsa_token}.
        uploaded.append((id_busca, filename, raw))
        return {
            "caminho_storage": f"buscas/{id_busca}/evidencias/{filename}",
            "hash": hashlib.sha256(raw).hexdigest(),
            "tsa_token": "BASE64TSR=",
        }

    import src.queue.etl_tasks as etl_tasks_mod

    monkeypatch.setattr(etl_tasks_mod, "fazer_upload_evidencia", fake_upload)
    return uploaded


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


@pytest.mark.unit
def test_pipeline_loads_person_evidence_and_audit_rows(sqlite_session, eager_celery, mock_minio):
    from src.queue.etl_tasks import run_pipeline

    result = ScraperResult(
        search_id=1,
        inquiry_id=1,
        source="dodf",
        source_url="https://example.test/dodf/1",
        scraped_at=datetime.now(UTC),
        raw_payload={
            "persons": [
                {
                    "full_name": "joão da silva",
                    "phones": ["(61) 9 8765-4321"],
                    "emails": ["alice@example.com"],
                }
            ],
            "bio": "Contato: bob@example.com",
        },
        media=[ScrapedMedia(filename="a.png", content_type="image/png", content_b64=_b64(b"payload"))],
    )

    async_result = run_pipeline(result.model_dump(mode="json"))
    summary = async_result.get()

    assert summary["search_id"] == 1
    assert len(summary["evidence_ids"]) == 1
    assert len(summary["person_ids"]) == 1

    session = sqlite_session()
    try:
        persons = session.query(Person).all()
        assert len(persons) == 1
        person = persons[0]
        assert person.full_name_normalized == "João da Silva"
        assert "+5561987654321" in person.phones
        assert "alice@example.com" in person.emails
        assert "bob@example.com" in person.emails
        assert 0.0 <= float(person.confidence_score) <= 1.0

        evidences = session.query(Evidence).all()
        assert len(evidences) == 1
        assert evidences[0].sha256  # non-empty hash

        actions = {row.action for row in session.query(AuditLog).all()}
        assert "etl.extract" in actions
        assert "etl.transform_normalize" in actions
        assert "etl.transform_entities" in actions
        assert "etl.transform_dedupe" in actions
        assert "etl.transform_minimize" in actions
        assert "etl.transform_confidence" in actions
        assert "etl.load" in actions
    finally:
        session.close()

    assert len(mock_minio) == 1


@pytest.mark.unit
def test_pipeline_publishes_etl_started_and_completed_events(sqlite_session, eager_celery, mock_minio, monkeypatch):
    """ETL stages publish lifecycle events to Kafka so SSE subscribers
    see ``ETL_STARTED`` (extract) and ``ETL_COMPLETED`` (load) without
    polling the audit log (#18)."""
    from src.queue import etl_tasks as etl_tasks_mod
    from src.queue.etl_tasks import run_pipeline

    class _RecordingPublisher:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def publish_json(self, topic, payload, key=None):
            self.calls.append({"topic": topic, "payload": payload})

    publisher = _RecordingPublisher()
    monkeypatch.setattr(etl_tasks_mod, "_get_publisher", lambda: publisher)

    result = ScraperResult(
        search_id=1,
        inquiry_id=1,
        source="dodf",
        source_url="https://example.test/dodf/1",
        scraped_at=datetime.now(UTC),
        raw_payload={"persons": [{"full_name": "Ana"}]},
        media=[],
    )
    run_pipeline(result.model_dump(mode="json")).get()

    event_types = [c["payload"]["event_type"] for c in publisher.calls]
    assert "ETL_STARTED" in event_types
    assert "ETL_COMPLETED" in event_types
    # Both keyed on the same search_id so the SSE consumer sees them in
    # order on the same partition.
    assert all(c["payload"]["search_id"] == "1" for c in publisher.calls)


@pytest.mark.unit
def test_pipeline_ignores_malformed_media_without_crashing(sqlite_session, eager_celery, mock_minio):
    from src.queue.etl_tasks import run_pipeline

    result = ScraperResult(
        search_id=1,
        inquiry_id=1,
        source="facebook",
        source_url="https://example.test/fb/x",
        scraped_at=datetime.now(UTC),
        raw_payload={"name": "Ana Beatriz"},
        media=[
            ScrapedMedia(filename="bad.png", content_type="image/png", content_b64="!!!not-b64!!!"),
            ScrapedMedia(filename="good.png", content_type="image/png", content_b64=_b64(b"ok")),
        ],
    )

    summary = run_pipeline(result.model_dump(mode="json")).get()
    assert len(summary["evidence_ids"]) == 1  # only the good media survived
    assert len(mock_minio) == 1
