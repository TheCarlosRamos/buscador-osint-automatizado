"""End-to-end ETL pipeline test: eager Celery + SQLite + mocked MinIO."""

from __future__ import annotations

import base64
import hashlib
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from database import connection as db_connection
from database.models import AuditLog, CollectionResult, Evidence, EvidencePerson, Inquiry, Person, Search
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
        # Issue #232 — M:N join row written alongside the denormalised
        # anchor. ``weight`` snapshots the Person's confidence at link
        # time so a renderer can rank evidence per person without
        # re-resolving. 1 person × 1 evidence -> 1 join row.
        join_rows = session.query(EvidencePerson).all()
        assert len(join_rows) == 1
        assert join_rows[0].evidence_id == evidences[0].id
        assert join_rows[0].person_id == person.id
        assert join_rows[0].weight == pytest.approx(float(person.confidence_score), abs=0.001)

        collection_results = session.query(CollectionResult).all()
        assert len(collection_results) == 1
        assert collection_results[0].raw_data["bio"] == "Contato: bob@example.com"
        assert collection_results[0].content_hash
        assert collection_results[0].status == "consolidated"

        actions = {row.action for row in session.query(AuditLog).all()}
        assert "collection.persist_scraper_result" in actions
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
        # Issue #232 — orphan evidence writes no M:N join rows either.
        assert session.query(EvidencePerson).count() == 0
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
        # Issue #232 — one M:N join row per (evidence, person) pair.
        # 3 evidence × 1 person = 3 rows. Weight matches the person's
        # confidence at link time (same value for every row since they
        # all link to the same person).
        join_rows = session.query(EvidencePerson).order_by(EvidencePerson.evidence_id).all()
        assert len(join_rows) == 3
        assert {jr.evidence_id for jr in join_rows} == {ev.id for ev in evidences}
        assert all(jr.person_id == person.id for jr in join_rows)
        assert all(jr.weight == pytest.approx(float(person.confidence_score), abs=0.001) for jr in join_rows)
    finally:
        session.close()


@pytest.mark.unit
def test_evidence_person_join_cascades_on_evidence_delete(sqlite_session):
    """Issue #232 — ``ON DELETE CASCADE`` on the join table's FK to
    ``evidences``: deleting an Evidence row drops its links rather
    than leaving orphan rows that point to a missing PK.

    The pipeline path is bypassed here because deleting an Evidence
    that already has audit-log rows pointing at it triggers an
    unrelated FK constraint (``audit_logs.evidence_id`` is RESTRICT).
    The cascade we own — Evidence→EvidencePerson — is tested directly:
    one Evidence + one Person + one join row, delete the Evidence,
    assert the join row is gone. Postgres enforces FKs natively;
    SQLite needs ``PRAGMA foreign_keys=ON``."""
    session = sqlite_session()
    try:
        session.execute(text("PRAGMA foreign_keys=ON"))
        # Hand-crafted minimal state: one Person + one Evidence + the
        # join row. No audit-log writer in the picture, so the delete
        # can fire without bumping into unrelated RESTRICT constraints.
        person = Person(
            search_id=1,
            full_name_normalized="Cascade Subject",
            name_dedup_key="name:cascade subject",
            confidence_score=0.5,
        )
        session.add(person)
        session.flush()
        evidence = Evidence(
            search_id=1,
            source="dodf",
            source_url="https://example.test",
            storage_path="x",
            sha256="a" * 64,
            content_type="image/png",
            person_id=person.id,
        )
        session.add(evidence)
        session.flush()
        session.add(EvidencePerson(evidence_id=evidence.id, person_id=person.id, weight=0.5))
        session.commit()

        # Sanity: 1 join row pre-delete.
        assert session.query(EvidencePerson).count() == 1

        session.delete(evidence)
        session.commit()

        # Cascade dropped the join row; the Person row outlives the
        # link (chain-of-custody on the Person is preserved).
        assert session.query(EvidencePerson).count() == 0
        assert session.query(Person).count() == 1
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
def test_pipeline_builds_rag_payload_and_skips_auto_ingestion_in_eager_mode(
    sqlite_session,
    eager_celery,
    mock_minio,
):
    """The normal ETL chain now prepares the RAG input automatically.

    Eager Celery is test-only, so the trigger task records a skip instead of
    loading embedding models/Qdrant inline.
    """
    from src.queue.etl_tasks import run_pipeline
    from src.rag.services.ingestion.etl_adapter import build_rag_scrap_from_etl_state

    result = ScraperResult(
        search_id=1,
        inquiry_id=1,
        source="wikipedia",
        source_url="https://example.test/wiki/ana",
        scraped_at=datetime.now(UTC),
        raw_payload={
            "title": "Ana Silva",
            "snippet": "Ana Silva aparece ligada a Empresa X.",
            "cpf": "12345678909",
            "intent": {"type": "CPF", "value": "12345678909"},
        },
        media=[],
    )

    state = {
        "search_id": 1,
        "inquiry_id": 1,
        "source": "wikipedia",
        "source_url": "https://example.test/wiki/ana",
        "scraped_at": result.scraped_at.isoformat(),
        "raw_payload": result.raw_payload,
        "persons": [],
    }
    rag_scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])
    assert rag_scrap is not None
    assert "title: Ana Silva" in rag_scrap["text"]
    assert "snippet: Ana Silva aparece ligada a Empresa X." in rag_scrap["text"]
    assert "12345678909" not in rag_scrap["text"]

    summary = run_pipeline(result.model_dump(mode="json")).get()

    assert summary["rag_alvo_id"] == "search_1"
    assert summary["rag_ingestion"]["reason"] == "celery_eager_mode"
    assert summary["rag_scrap_count"] == 1
    assert "rag_scraps" not in summary


@pytest.mark.unit
def test_trigger_rag_ingestion_dispatches_internal_rag_task(sqlite_session, monkeypatch):
    from database.models import AuditLog
    from src.queue import etl_tasks as etl_tasks_mod

    dispatched: list[dict] = []

    class _AsyncResult:
        id = "rag-job-1"

    def _fake_enqueue(*, alvo_id, scraps, inquiry_id, search_id):
        dispatched.append(
            {
                "alvo_id": alvo_id,
                "scraps": scraps,
                "inquiry_id": inquiry_id,
                "search_id": search_id,
            }
        )
        return _AsyncResult()

    monkeypatch.setattr(etl_tasks_mod, "_enqueue_rag_ingestion", _fake_enqueue)
    monkeypatch.setattr(etl_tasks_mod, "_get_publisher", lambda: None)

    result = etl_tasks_mod.trigger_rag_ingestion(
        {
            "search_id": 1,
            "inquiry_id": 1,
            "rag_alvo_id": "search_1",
            "rag_scraps": [{"id": "s1", "text": "Ana Silva"}],
        }
    )

    assert result["rag_ingestion"]["status"] == "dispatched"
    assert result["rag_ingestion"]["job_id"] == "rag-job-1"
    assert dispatched == [
        {
            "alvo_id": "search_1",
            "scraps": [{"id": "s1", "text": "Ana Silva"}],
            "inquiry_id": "1",
            "search_id": 1,
        }
    ]

    session = sqlite_session()
    try:
        audit = session.query(AuditLog).filter(AuditLog.action == "rag.ingestion_dispatched").one()
        assert audit.entity_id == "1"
        assert audit.payload["job_id"] == "rag-job-1"
    finally:
        session.close()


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
def test_pipeline_creates_person_from_ner_when_scraper_has_only_text(
    sqlite_session,
    eager_celery,
    mock_minio,
    monkeypatch,
):
    """Text-only scraper hits must still feed dossier link inference.

    Many migrated scrapers return only title/url/snippet. When NER finds a
    person in that text, the ETL should create a Person row so repeated hits
    across sources can merge and expose ``sources`` to the PDF.
    """
    from src.etl import entities as entities_mod
    from src.queue.etl_tasks import run_pipeline

    def _fake_ner(text: str) -> dict[str, list[str]]:
        if "João Silva" in text:
            return {"persons": ["João Silva"], "organizations": [], "locations": []}
        return {"persons": [], "organizations": [], "locations": []}

    monkeypatch.setattr(entities_mod, "extract_named_entities", _fake_ner)

    first = ScraperResult(
        search_id=1,
        inquiry_id=1,
        source="dou",
        source_url="https://example.test/dou/1",
        scraped_at=datetime.now(UTC),
        raw_payload={"title": "Portaria referente a João Silva"},
        media=[],
    )
    second = ScraperResult(
        search_id=1,
        inquiry_id=1,
        source="jusbrasil",
        source_url="https://example.test/jus/1",
        scraped_at=datetime.now(UTC),
        raw_payload={"title": "Processo menciona João Silva"},
        media=[],
    )

    run_pipeline(first.model_dump(mode="json")).get()
    run_pipeline(second.model_dump(mode="json")).get()

    session = sqlite_session()
    try:
        person = session.query(Person).one()
        assert person.full_name_normalized == "João Silva"
        assert sorted((person.extras or {}).get("_sources", [])) == ["dou", "jusbrasil"]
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
