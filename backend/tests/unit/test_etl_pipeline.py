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
        # Issue #222 — the load stage anchors each new evidence row to
        # the highest-confidence Person produced by the same scrape so
        # the dossier renderer can group evidence per person.
        assert evidences[0].person_id == person.id

        actions = {row.action for row in session.query(AuditLog).all()}
        assert "etl.extract" in actions
        assert "etl.transform_normalize" in actions
        assert "etl.transform_entities" in actions
        assert "etl.transform_dedupe" in actions
        assert "etl.transform_minimize" in actions
        assert "etl.transform_confidence" in actions
        assert "etl.load" in actions
        # Issue #152: each ETL-captured evidence must get its own
        # ``evidence.create`` audit row with the indexed ``evidence_id`` FK
        # so chain-of-custody lookups work.
        assert "evidence.create" in actions
    finally:
        session.close()

    assert len(mock_minio) == 1


@pytest.mark.unit
def test_pipeline_writes_per_evidence_audit_row_findable_by_get_history(sqlite_session, eager_celery, mock_minio):
    """#152: the ETL ``load`` must call ``persist_evidencia`` per evidence so
    ``audit.service.get_history_by_evidence`` returns the captured row.

    Before the fix, the bulk ``etl.load`` row carried only ``target_table='searches'``
    and a ``details["evidence_ids"]`` blob — never the indexed ``evidence_id`` FK.
    """
    from src.audit.service import get_history_by_evidence
    from src.queue.etl_tasks import run_pipeline

    result = ScraperResult(
        search_id=1,
        inquiry_id=1,
        source="dodf",
        source_url="https://example.test/dodf/1",
        scraped_at=datetime.now(UTC),
        raw_payload={"persons": []},
        media=[
            ScrapedMedia(filename="a.png", content_type="image/png", content_b64=_b64(b"a")),
            ScrapedMedia(filename="b.png", content_type="image/png", content_b64=_b64(b"b")),
        ],
    )
    summary = run_pipeline(result.model_dump(mode="json")).get()

    assert len(summary["evidence_ids"]) == 2

    session = sqlite_session()
    try:
        # Per-evidence audit row, one per id, with the FK populated.
        for ev_id in summary["evidence_ids"]:
            history = get_history_by_evidence(session, ev_id)
            actions = [row.action for row in history]
            assert "evidence.create" in actions, f"evidence {ev_id} missing audit row"
            create_row = next(row for row in history if row.action == "evidence.create")
            assert create_row.evidence_id == ev_id
            assert create_row.actor == "system:etl"

        # Bulk summary row still exists for per-pipeline-run telemetry.
        bulk = session.query(AuditLog).filter(AuditLog.action == "etl.load").all()
        assert len(bulk) == 1
        assert set(bulk[0].payload["evidence_ids"]) == set(summary["evidence_ids"])
    finally:
        session.close()


@pytest.mark.unit
def test_pipeline_leaves_evidence_orphan_when_no_persons_extracted(sqlite_session, eager_celery, mock_minio):
    """Issue #222 — when a scrape produces media but no Person rows,
    every Evidence row stays orphan (``person_id IS NULL``). The
    Prometheus orphan counter advances so operators can alert on a
    rising orphan rate."""
    from src.queue.etl_tasks import run_pipeline
    from src.queue.monitoring import EVIDENCE_PERSON_LINK_TOTAL

    orphan_before = EVIDENCE_PERSON_LINK_TOTAL.labels(outcome="orphan")._value.get()

    result = ScraperResult(
        search_id=1,
        inquiry_id=1,
        source="dodf",
        source_url="https://example.test/dodf/1",
        scraped_at=datetime.now(UTC),
        # ``persons=[]`` and a raw_payload with no name surface so
        # transform_normalize / transform_entities don't synthesise one.
        raw_payload={"persons": []},
        media=[ScrapedMedia(filename="a.png", content_type="image/png", content_b64=_b64(b"a"))],
    )
    summary = run_pipeline(result.model_dump(mode="json")).get()

    assert len(summary["evidence_ids"]) == 1
    assert summary["person_ids"] == []

    session = sqlite_session()
    try:
        ev = session.get(Evidence, summary["evidence_ids"][0])
        assert ev is not None
        assert ev.person_id is None
    finally:
        session.close()

    orphan_after = EVIDENCE_PERSON_LINK_TOTAL.labels(outcome="orphan")._value.get()
    assert orphan_after == orphan_before + 1


@pytest.mark.unit
def test_pipeline_links_all_evidence_in_run_to_chosen_person(sqlite_session, eager_celery, mock_minio):
    """Issue #222 — when one scrape produces N media + 1 person, every
    Evidence row in the run shares the same ``person_id`` so the
    dossier renderer can group them as a single attribution. (The
    multi-person tie-break — pick highest confidence — is exercised
    transitively because :func:`src.etl.dedupe.dedupe_within_batch`
    collapses near-duplicates within a scrape; a real multi-person
    scrape with overlapping identifiers merges down to one Person row,
    matching the behaviour we want here.)"""
    from src.queue.etl_tasks import run_pipeline

    result = ScraperResult(
        search_id=1,
        inquiry_id=1,
        source="dodf",
        source_url="https://example.test/dodf/1",
        scraped_at=datetime.now(UTC),
        raw_payload={"persons": [{"full_name": "Eduardo Multi"}]},
        media=[
            ScrapedMedia(filename="a.png", content_type="image/png", content_b64=_b64(b"a")),
            ScrapedMedia(filename="b.png", content_type="image/png", content_b64=_b64(b"b")),
            ScrapedMedia(filename="c.png", content_type="image/png", content_b64=_b64(b"c")),
        ],
    )
    summary = run_pipeline(result.model_dump(mode="json")).get()

    assert len(summary["evidence_ids"]) == 3
    assert len(summary["person_ids"]) == 1

    session = sqlite_session()
    try:
        person = session.query(Person).one()
        evidences = session.query(Evidence).order_by(Evidence.id).all()
        assert len(evidences) == 3
        for ev in evidences:
            assert ev.person_id == person.id, (
                f"evidence {ev.id} not linked: person_id={ev.person_id} expected={person.id}"
            )
    finally:
        session.close()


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
def test_pipeline_persists_ner_entities_under_person_extras(sqlite_session, eager_celery, mock_minio, monkeypatch):
    """spaCy NER (#53): organisations/locations/persons_mentioned the
    model surfaces in raw_payload land in ``Person.extras`` so the
    dossier renderer and the downstream graph builder can read them
    without re-running NER."""
    from src.etl import entities as entities_mod
    from src.queue.etl_tasks import run_pipeline

    def _fake_ner(text: str) -> dict[str, list[str]]:
        if "Petrobras" in text or "Brasília" in text:
            return {
                "persons": ["Maria Souza"],
                "organizations": ["Petrobras"],
                "locations": ["Brasília"],
            }
        return {"persons": [], "organizations": [], "locations": []}

    monkeypatch.setattr(entities_mod, "extract_named_entities", _fake_ner)

    result = ScraperResult(
        search_id=1,
        inquiry_id=1,
        source="dodf",
        source_url="https://example.test/dodf/1",
        scraped_at=datetime.now(UTC),
        raw_payload={
            # ``extended`` profile keeps ``extras`` past the LGPD
            # minimization step so the NER enrichment survives to the
            # DB. The default profile drops ``extras`` by design.
            "minimization_profile": "extended",
            "persons": [{"full_name": "joão da silva"}],
            "bio": "Trabalha na Petrobras em Brasília. Ver Maria Souza.",
        },
        media=[],
    )
    run_pipeline(result.model_dump(mode="json")).get()

    session = sqlite_session()
    try:
        person = session.query(Person).one()
        extras = person.extras or {}
        assert "Petrobras" in extras.get("organizations", [])
        assert "Brasília" in extras.get("locations", [])
        assert "Maria Souza" in extras.get("persons_mentioned", [])
    finally:
        session.close()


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
