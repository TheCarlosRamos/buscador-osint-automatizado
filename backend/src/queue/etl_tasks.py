"""Chained Celery ETL tasks.

Pipeline: extract → transform_normalize → transform_entities → transform_dedupe
         → transform_minimize → transform_confidence → load
         → build_person_graph → trigger_rag_ingestion

State is a JSON-serializable dict passed from stage to stage. Only `load`
touches the database — transforms are pure, so they're trivially testable
without Postgres.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from typing import Any

import redis as redis_lib
import structlog
from celery import chain
from pydantic import ValidationError
from sqlalchemy import insert, select, update
from storage.services import fazer_upload_evidencia

from database.connection import SessionLocal
from database.models import CollectionResult, Evidence, EvidencePerson, Source
from src.audit.service import record_audit
from src.collection.service import persist_evidencia
from src.core.celery_app import app
from src.core.config import RedisSettings
from src.etl import confidence, dedupe, entities, minimize, normalize
from src.etl.schemas import ScraperResult
from src.events import EventType, publish_event
from src.events.kafka import KafkaEventPublisher
from src.orchestration.service import maybe_mark_search_completed
from src.persons.service import process_person
from src.queue.etl_base import BaseETLTask
from src.queue.monitoring import EVIDENCE_PERSON_LINK_TOTAL
from src.rag.services.ingestion.etl_adapter import build_rag_scrap_from_etl_state, rag_alvo_id

logger = structlog.get_logger(__name__)


# Lazy module-level publisher. Celery workers run in their own process,
# so they can't share the FastAPI ``app.state.kafka_publisher``. We
# build one on first use and reuse it for the worker's lifetime;
# ``Producer`` instances are thread-safe per librdkafka.
_publisher: KafkaEventPublisher | None = None
_redis_client: redis_lib.Redis | None = None


def _get_publisher() -> KafkaEventPublisher | None:
    """Build (and cache) a publisher on first use.

    Returns ``None`` if the broker is unreachable so the ETL pipeline
    keeps working in degraded mode (audit logs are still the source of
    truth; the SSE stream is opportunistic).
    """
    global _publisher
    if _publisher is not None:
        return _publisher
    try:
        _publisher = KafkaEventPublisher()
    except Exception as exc:  # noqa: BLE001
        logger.warning("etl_publisher_init_failed", error=str(exc))
        return None
    return _publisher


def _get_redis_client() -> redis_lib.Redis | None:
    """Build the Redis client used to reconcile scraper and ETL completion."""
    global _redis_client
    if _redis_client is not None:
        return _redis_client
    try:
        settings = RedisSettings()
        _redis_client = redis_lib.from_url(settings.url, decode_responses=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("etl_redis_init_failed", error=str(exc))
        return None
    return _redis_client


def _try_complete_search(search_id: int) -> None:
    redis_client = _get_redis_client()
    if redis_client is None:
        return
    session = SessionLocal()
    try:
        completed = maybe_mark_search_completed(
            session,
            search_id,
            redis_client=redis_client,
            publisher=_get_publisher(),
        )
        if completed:
            session.commit()
        else:
            session.rollback()
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        logger.warning("etl_search_completion_check_failed", search_id=search_id, error=str(exc))
    finally:
        session.close()


def _audit(state: dict[str, Any], action: str, payload: dict[str, Any]) -> None:
    state.setdefault("stage_audit", []).append(
        {
            "action": action,
            "payload": payload,
            "at": datetime.now(UTC).isoformat(),
        }
    )


def _parse_scraped_at(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


def _persist_collection_result(session, state: dict[str, Any]) -> int:
    """Persist one durable textual result for a ScraperResult.

    Binary media becomes ``Evidence`` below. The structured raw payload also
    needs a durable home so generated dossiers can include sources that found
    results but did not produce screenshots/downloads.
    """
    raw_payload = dict(state.get("raw_payload") or {})
    canonical = json.dumps(raw_payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    source_name = str(state.get("source") or "")
    source_id = None
    if source_name:
        source_id = session.execute(select(Source.id).where(Source.name == source_name)).scalar_one_or_none()

    row = CollectionResult(
        search_id=state["search_id"],
        source_id=source_id,
        status="consolidated",
        raw_data=raw_payload,
        size_bytes=len(canonical),
        content_hash=hashlib.sha256(canonical).hexdigest(),
        attempts=1,
        collected_at=_parse_scraped_at(state.get("scraped_at")),
    )
    session.add(row)
    session.flush()
    record_audit(
        session,
        actor="system:etl",
        action="collection.persist_scraper_result",
        target_table="collection_results",
        target_id=row.id,
        ip=None,
        user_agent=None,
        details={
            "search_id": state["search_id"],
            "source": source_name,
            "content_hash": row.content_hash,
            "size_bytes": row.size_bytes,
        },
    )
    return row.id


@app.task(base=BaseETLTask, name="src.queue.etl.extract", bind=True)
def extract(self, scraper_result_dict: dict[str, Any]) -> dict[str, Any]:
    """Validate the ScraperResult contract and upload media to MinIO.

    Malformed media is logged and dropped (AC #6). A malformed top-level
    shape raises — the pipeline should never proceed on a bad contract.
    """
    try:
        result = ScraperResult.model_validate(scraper_result_dict)
    except ValidationError as exc:
        logger.error("etl_extract_invalid_scraper_result", error=str(exc))
        # Best-effort: tell any SSE subscriber the pipeline failed.
        # The search_id may be missing on malformed input, so we only
        # publish when it parses successfully enough to surface one.
        if isinstance(scraper_result_dict, dict) and scraper_result_dict.get("search_id"):
            publish_event(
                _get_publisher(),
                event_type=EventType.ETL_FAILED,
                search_id=scraper_result_dict["search_id"],
                details={"stage": "extract", "error": str(exc)[:512]},
            )
        raise

    publish_event(
        _get_publisher(),
        event_type=EventType.ETL_STARTED,
        search_id=result.search_id,
        details={"stage": "extract", "media_count": len(result.media)},
    )

    evidence_refs: list[dict[str, Any]] = []
    for media in result.media:
        try:
            raw = base64.b64decode(media.content_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            logger.warning(
                "etl_extract_malformed_media",
                filename=media.filename,
                error=str(exc),
                search_id=result.search_id,
            )
            continue

        try:
            upload = fazer_upload_evidencia(result.search_id, media.filename, raw)
        except Exception as exc:
            logger.warning(
                "etl_extract_media_upload_failed",
                filename=media.filename,
                error=str(exc),
                search_id=result.search_id,
            )
            continue

        evidence_refs.append(
            {
                "storage_path": upload["caminho_storage"],
                "sha256": upload["hash"],
                "tsa_token": upload["tsa_token"],
                "tsa_cert_serial": upload.get("tsa_cert_serial"),
                "tsa_cert_issuer": upload.get("tsa_cert_issuer"),
                "tsa_cert_not_after": upload.get("tsa_cert_not_after"),
                "tsa_url_used": upload.get("tsa_url_used"),
                "content_type": media.content_type,
                "filename": media.filename,
                "size_bytes": len(raw),
            }
        )

    seed_persons: list[dict[str, Any]] = list(result.raw_payload.get("persons", []))
    if not seed_persons and isinstance(result.raw_payload.get("name"), str):
        seed_persons.append({"full_name": result.raw_payload["name"]})

    state: dict[str, Any] = {
        "search_id": result.search_id,
        "inquiry_id": result.inquiry_id,
        "source": result.source,
        "source_url": result.source_url,
        "scraped_at": result.scraped_at.isoformat(),
        "raw_payload": result.raw_payload,
        "evidence_refs": evidence_refs,
        "persons": seed_persons,
        "minimization_profile": result.raw_payload.get("minimization_profile", "default"),
    }
    _audit(
        state,
        "etl.extract",
        {"media_count": len(evidence_refs), "seed_persons": len(seed_persons)},
    )
    return state


@app.task(base=BaseETLTask, name="src.queue.etl.transform_normalize", bind=True)
def transform_normalize(self, state: dict[str, Any]) -> dict[str, Any]:
    """Normalize names, phones, and emails on every seed person."""
    normalized: list[dict[str, Any]] = []
    for person in state.get("persons", []):
        try:
            full_name = normalize.normalize_name(person.get("full_name", ""))
            phones = [p for p in (normalize.normalize_phone(x) for x in person.get("phones", [])) if p]
            emails = [e for e in (normalize.normalize_email(x) for x in person.get("emails", [])) if e]
            normalized.append(
                {
                    "full_name": full_name,
                    "name_dedup_key": normalize.name_dedup_key(full_name),
                    "aliases": person.get("aliases", []),
                    "phones": phones,
                    "emails": emails,
                    "addresses": list(person.get("addresses", [])),
                    "extras": dict(person.get("extras", {})),
                }
            )
        except Exception as exc:
            logger.warning("etl_normalize_skipped_person", error=str(exc))

    state["persons"] = normalized
    _audit(state, "etl.transform_normalize", {"persons": len(normalized)})
    return state


@app.task(base=BaseETLTask, name="src.queue.etl.transform_entities", bind=True)
def transform_entities(self, state: dict[str, Any]) -> dict[str, Any]:
    """Extract phones/emails/cpfs/etc. from raw_payload; attach to first person."""
    try:
        found = entities.extract_entities(state.get("raw_payload", {}))
    except Exception as exc:
        logger.warning("etl_entities_scan_failed", error=str(exc))
        # Default empty result includes both regex + NER keys so
        # downstream code can rely on the shape unconditionally.
        found = {
            "emails": [],
            "phones": [],
            "cpfs": [],
            "cnpjs": [],
            "urls": [],
            "dates": [],
            "persons": [],
            "organizations": [],
            "locations": [],
        }

    persons = state.get("persons") or []
    if not persons:
        if found["persons"]:
            persons.extend(
                {
                    "full_name": name,
                    "name_dedup_key": "",
                    "aliases": [],
                    "phones": [],
                    "emails": [],
                    "addresses": [],
                    "extras": {"extracted_by": "ner"},
                }
                for name in found["persons"]
            )
        elif found["phones"] or found["emails"]:
            persons.append(
                {
                    "full_name": "",
                    "name_dedup_key": "",
                    "aliases": [],
                    "phones": [],
                    "emails": [],
                    "addresses": [],
                    "extras": {},
                }
            )

    if persons:
        target = persons[0]
        target["phones"] = sorted(set(target.get("phones", []) + found["phones"]))
        target["emails"] = sorted(set(target.get("emails", []) + found["emails"]))
        extras = target.setdefault("extras", {})
        if found["cpfs"]:
            extras["cpfs"] = sorted(set(extras.get("cpfs", []) + found["cpfs"]))
        if found["cnpjs"]:
            extras["cnpjs"] = sorted(set(extras.get("cnpjs", []) + found["cnpjs"]))
        if found["urls"]:
            extras["urls"] = sorted(set(extras.get("urls", []) + found["urls"]))
        if found["dates"]:
            extras["dates"] = sorted(set(extras.get("dates", []) + found["dates"]))
        # spaCy NER enrichment (#53). Stored under ``persons_mentioned``
        # so the key doesn't collide with the top-level ``persons`` list
        # that holds the rows we're about to load.
        if found.get("persons"):
            extras["persons_mentioned"] = sorted(set(extras.get("persons_mentioned", []) + found["persons"]))
        if found.get("organizations"):
            extras["organizations"] = sorted(set(extras.get("organizations", []) + found["organizations"]))
        if found.get("locations"):
            extras["locations"] = sorted(set(extras.get("locations", []) + found["locations"]))

    state["persons"] = persons
    _audit(state, "etl.transform_entities", {"found": {k: len(v) for k, v in found.items()}})
    return state


@app.task(base=BaseETLTask, name="src.queue.etl.transform_dedupe", bind=True)
def transform_dedupe(self, state: dict[str, Any]) -> dict[str, Any]:
    """Collapse near-duplicate persons within this batch."""
    before = len(state.get("persons", []))
    deduped = dedupe.dedupe_within_batch(state.get("persons", []))
    state["persons"] = deduped
    _audit(state, "etl.transform_dedupe", {"before": before, "after": len(deduped)})
    return state


@app.task(base=BaseETLTask, name="src.queue.etl.transform_minimize", bind=True)
def transform_minimize(self, state: dict[str, Any]) -> dict[str, Any]:
    """Drop fields outside the LGPD allowlist for this profile."""
    profile = state.get("minimization_profile", "default")
    state["persons"] = [minimize.minimize(p, profile) for p in state.get("persons", [])]
    _audit(state, "etl.transform_minimize", {"profile": profile, "persons": len(state["persons"])})
    return state


@app.task(base=BaseETLTask, name="src.queue.etl.transform_confidence", bind=True)
def transform_confidence(self, state: dict[str, Any]) -> dict[str, Any]:
    """Attach a confidence score to every person."""
    source = state.get("source", "")
    for person in state.get("persons", []):
        person["confidence_score"] = confidence.compute_confidence(person, source)
    _audit(state, "etl.transform_confidence", {"source": source, "persons": len(state["persons"])})
    return state


@app.task(base=BaseETLTask, name="src.queue.etl.load", bind=True)
def load(self, state: dict[str, Any]) -> dict[str, Any]:
    """Persist Evidence + Person rows and emit the per-stage audit trail.

    One transaction for the whole state. On failure, retry with backoff.
    """
    session = SessionLocal()
    try:
        search_id = state["search_id"]
        publisher = _get_publisher()
        collection_result_id = _persist_collection_result(session, state)
        evidence_ids: list[int] = []
        for ref in state.get("evidence_refs", []):
            # ``extract`` already uploaded the bytes via fazer_upload_evidencia
            # (#69 / #68) — call the pre-uploaded persist helper instead of
            # constructing Evidence directly so a per-evidence ``evidence.create``
            # audit row + DOSSIER_GENERATION_PROGRESS event land alongside the
            # row. Closes #152.
            ev = persist_evidencia(
                session,
                search_id=search_id,
                source=state.get("source", ""),
                source_url=state.get("source_url", ""),
                content_type=ref["content_type"],
                storage_path=ref["storage_path"],
                sha256=ref["sha256"],
                size_bytes=ref.get("size_bytes", 0),
                tsa_token=ref.get("tsa_token"),
                tsa_cert_serial=ref.get("tsa_cert_serial"),
                tsa_cert_issuer=ref.get("tsa_cert_issuer"),
                tsa_cert_not_after=ref.get("tsa_cert_not_after"),
                tsa_url_used=ref.get("tsa_url_used"),
                actor="system:etl",
                publisher=publisher,
            )
            evidence_ids.append(ev.id)

        person_ids: list[int] = []
        source = state.get("source") or "default"
        # Track which Person row in this run carries the highest
        # confidence — that's the anchor for the evidence-link pass
        # below (#222). ``process_person`` returns the upserted row;
        # we read ``confidence_score`` off it (Decimal) for comparison.
        link_target_id: int | None = None
        link_target_confidence = -1.0
        # Per-person confidence snapshot for the M:N join writes (#232)
        # — the link weight is the Person's confidence at link time, so
        # a renderer can rank evidence per person without re-resolving.
        person_confidences: list[tuple[int, float]] = []
        for person in state.get("persons", []):
            row = process_person(session, search_id, person, source=source)
            person_ids.append(row.id)
            row_confidence = float(row.confidence_score or 0.0)
            person_confidences.append((row.id, row_confidence))
            if row_confidence > link_target_confidence:
                link_target_confidence = row_confidence
                link_target_id = row.id

        # Link this run's evidence to the chosen Person (#222). One
        # ScraperResult typically yields 1..N persons + 0..M media; the
        # FK is single-valued so we anchor every new evidence row to
        # the highest-confidence person from the same scrape. Empty
        # ``persons`` list -> evidence stays orphan (NULL person_id),
        # tracked in the orphan counter for operator visibility.
        evidence_total = len(evidence_ids)
        if link_target_id is not None and evidence_ids:
            session.execute(update(Evidence).where(Evidence.id.in_(evidence_ids)).values(person_id=link_target_id))
            linked_count = evidence_total
        else:
            linked_count = 0
        orphan_count = evidence_total - linked_count
        if linked_count:
            EVIDENCE_PERSON_LINK_TOTAL.labels(outcome="linked").inc(linked_count)
        if orphan_count:
            EVIDENCE_PERSON_LINK_TOTAL.labels(outcome="orphan").inc(orphan_count)

        # M:N join rows (#232) — one (evidence, person) per pair from
        # this scrape, with weight = Person's confidence snapshot. The
        # denormalised ``Evidence.person_id`` above keeps existing
        # consumers fast; this table lets a future renderer attribute
        # one evidence to multiple persons (multi-person scrapes).
        link_rows_count = 0
        if evidence_ids and person_confidences:
            session.execute(
                insert(EvidencePerson),
                [
                    {"evidence_id": ev_id, "person_id": p_id, "weight": weight}
                    for ev_id in evidence_ids
                    for p_id, weight in person_confidences
                ],
            )
            link_rows_count = len(evidence_ids) * len(person_confidences)

        logger.info(
            "evidence_person_linked",
            search_id=search_id,
            persons_linked=1 if linked_count else 0,
            evidence_total=evidence_total,
            evidence_orphan_count=orphan_count,
            link_target_person_id=link_target_id,
            link_rows_count=link_rows_count,
        )

        for entry in state.get("stage_audit", []):
            record_audit(
                session,
                actor="system:etl",
                action=entry["action"],
                target_table="searches",
                target_id=search_id,
                ip=None,
                user_agent=None,
                details={**entry["payload"], "at": entry["at"]},
            )
        record_audit(
            session,
            actor="system:etl",
            action="etl.load",
            target_table="searches",
            target_id=search_id,
            ip=None,
            user_agent=None,
            details={
                "collection_result_id": collection_result_id,
                "evidence_ids": evidence_ids,
                "person_ids": person_ids,
            },
        )
        rag_scrap = build_rag_scrap_from_etl_state(state, evidence_ids=evidence_ids, person_ids=person_ids)
        rag_scraps = [rag_scrap] if rag_scrap is not None else []
        session.commit()
        publish_event(
            _get_publisher(),
            event_type=EventType.ETL_COMPLETED,
            search_id=search_id,
            details={
                "evidence_count": len(evidence_ids),
                "person_count": len(person_ids),
            },
        )
        return {
            "search_id": search_id,
            "inquiry_id": state.get("inquiry_id"),
            "evidence_ids": evidence_ids,
            "person_ids": person_ids,
            "rag_alvo_id": rag_alvo_id(search_id),
            "rag_scraps": rag_scraps,
        }
    except Exception as exc:
        session.rollback()
        logger.error("etl_load_failed", error=str(exc), search_id=state.get("search_id"))
        publish_event(
            _get_publisher(),
            event_type=EventType.ETL_FAILED,
            search_id=state.get("search_id", 0),
            details={"stage": "load", "error": str(exc)[:512]},
        )
        self.retry_with_backoff(exc)
        raise
    finally:
        session.close()


@app.task(base=BaseETLTask, name="src.queue.etl.build_person_graph", bind=True)
def build_person_graph(self, load_result: dict[str, Any]) -> dict[str, Any]:
    """Cross-search person-graph linkage (#54).

    Chained after :func:`load`; receives the load result dict and runs
    :func:`src.persons.graph.build_links_for_search` against the freshly-
    persisted persons. Idempotent — re-running on the same search
    yields no new links because of the UNIQUE constraint on the
    ordered pair.
    """
    search_id = load_result.get("search_id")
    if not search_id:
        return {"links_created": 0, "search_id": None}

    from src.persons.graph import build_links_for_search  # noqa: PLC0415

    session = SessionLocal()
    try:
        new_link_ids = build_links_for_search(session, int(search_id))
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.error("etl_build_person_graph_failed", error=str(exc), search_id=search_id)
        # Don't retry — the link-builder is idempotent and the next ETL
        # run will catch up. We don't want to wedge the chain on a
        # transient DB blip.
        return {"links_created": 0, "search_id": search_id, "error": str(exc)[:256]}
    finally:
        session.close()

    return {
        **load_result,
        "links_created": len(new_link_ids),
        "link_ids": new_link_ids,
    }


def _enqueue_rag_ingestion(
    *,
    alvo_id: str,
    scraps: list[dict[str, Any]],
    inquiry_id: str,
    search_id: int,
):
    from src.rag.workers.tasks import process_etl_scraps  # noqa: PLC0415

    return process_etl_scraps.apply_async(
        args=[alvo_id, scraps, inquiry_id, search_id],
        queue="rag",
    )


def _record_rag_trigger_audit(search_id: int, action: str, details: dict[str, Any]) -> None:
    """Record audit logs for RAG ingestion triggers.

    Note: This opens a fresh SessionLocal() per call, which is appropriate
    because the trigger runs once at the end of the ETL chain. If this is
    ever repurposed to run inside a loop, it should accept a session object
    instead to avoid connection churn.
    """
    session = SessionLocal()
    try:
        record_audit(
            session,
            actor="system:etl",
            action=action,
            target_table="searches",
            target_id=search_id,
            ip=None,
            user_agent=None,
            details=details,
        )
        session.commit()
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        logger.warning("rag_trigger_audit_failed", search_id=search_id, action=action, error=str(exc))
    finally:
        session.close()


def _rag_trigger_output(
    load_result: dict[str, Any],
    *,
    rag_scrap_count: int,
    rag_ingestion: dict[str, Any],
) -> dict[str, Any]:
    output = dict(load_result)
    output.pop("rag_scraps", None)
    output["rag_scrap_count"] = rag_scrap_count
    output["rag_ingestion"] = rag_ingestion
    return output


@app.task(base=BaseETLTask, name="src.queue.etl.trigger_rag_ingestion", bind=True)
def trigger_rag_ingestion(self, load_result: dict[str, Any]) -> dict[str, Any]:
    """Dispatch automatic RAG ingestion after the ETL chain has loaded data.

    This task is intentionally best-effort: Qdrant/Ollama/embedding outages
    must not undo the ETL load or the chain-of-custody records that already
    committed. Operators get an audit row either way.

    Any errors encountered during dispatch are truncated to 512 characters
    in the audit payload to prevent unbounded storage usage on stack traces.
    """
    search_id = load_result.get("search_id")
    inquiry_id = load_result.get("inquiry_id")
    rag_scraps = list(load_result.get("rag_scraps") or [])
    if not search_id:
        return _rag_trigger_output(
            load_result,
            rag_scrap_count=len(rag_scraps),
            rag_ingestion={"status": "skipped", "reason": "missing_search_id"},
        )
    if not inquiry_id:
        result = {"status": "skipped", "reason": "missing_inquiry_id"}
        _record_rag_trigger_audit(int(search_id), "rag.ingestion_skipped", result)
        _try_complete_search(int(search_id))
        return _rag_trigger_output(load_result, rag_scrap_count=len(rag_scraps), rag_ingestion=result)
    if not rag_scraps:
        result = {"status": "skipped", "reason": "empty_rag_scraps"}
        _record_rag_trigger_audit(int(search_id), "rag.ingestion_skipped", result)
        _try_complete_search(int(search_id))
        return _rag_trigger_output(load_result, rag_scrap_count=0, rag_ingestion=result)

    alvo_id = str(load_result.get("rag_alvo_id") or rag_alvo_id(int(search_id)))
    inquiry_id_str = str(inquiry_id)

    # Eager Celery is used heavily by unit tests. Avoid loading embedding
    # models/Qdrant in that mode unless a targeted test opts in.
    if app.conf.task_always_eager and os.environ.get("RAG_AUTO_INGESTION_EAGER") != "1":
        result = {
            "status": "skipped",
            "reason": "celery_eager_mode",
            "alvo_id": alvo_id,
            "scrap_count": len(rag_scraps),
        }
        _record_rag_trigger_audit(int(search_id), "rag.ingestion_skipped", result)
        _try_complete_search(int(search_id))
        return _rag_trigger_output(load_result, rag_scrap_count=len(rag_scraps), rag_ingestion=result)

    try:
        payload_size_bytes = sys.getsizeof(str(rag_scraps))
        logger.info(
            "dispatching_rag_ingestion",
            search_id=search_id,
            scrap_count=len(rag_scraps),
            payload_size_bytes=payload_size_bytes,
        )

        async_result = _enqueue_rag_ingestion(
            alvo_id=alvo_id,
            scraps=rag_scraps,
            inquiry_id=inquiry_id_str,
            search_id=int(search_id),
        )
    except Exception as exc:  # noqa: BLE001
        result = {
            "status": "failed_to_dispatch",
            "error": str(exc)[:512],
            "alvo_id": alvo_id,
            "scrap_count": len(rag_scraps),
        }
        logger.warning("rag_ingestion_dispatch_failed", search_id=search_id, error=str(exc))
        _record_rag_trigger_audit(int(search_id), "rag.ingestion_dispatch_failed", result)
        _try_complete_search(int(search_id))
        return _rag_trigger_output(load_result, rag_scrap_count=len(rag_scraps), rag_ingestion=result)

    result = {
        "status": "dispatched",
        "job_id": getattr(async_result, "id", None),
        "alvo_id": alvo_id,
        "inquiry_id": inquiry_id_str,
        "scrap_count": len(rag_scraps),
    }
    _record_rag_trigger_audit(int(search_id), "rag.ingestion_dispatched", result)
    publish_event(
        _get_publisher(),
        event_type=EventType.DOSSIER_GENERATION_PROGRESS,
        search_id=int(search_id),
        details={"stage": "rag_ingestion_dispatched", **result},
    )
    _try_complete_search(int(search_id))
    return _rag_trigger_output(load_result, rag_scrap_count=len(rag_scraps), rag_ingestion=result)


@app.task(name="src.queue.etl.run_pipeline", bind=False)
def run_pipeline(scraper_result_dict: dict[str, Any]) -> Any:
    """Public entrypoint: enqueues the full chain.

    Callers enqueue with `run_pipeline(result.model_dump(mode='json'))`
    and receive a Celery AsyncResult.

    Registered as a named Celery task so workers can dispatch via
    ``send_task("src.queue.etl.run_pipeline", ...)`` without importing
    backend on the workers' PYTHONPATH (issue #254). The backend Celery
    worker (issue #255) consumes the ``etl`` queue and runs this task.
    """
    return chain(
        extract.s(scraper_result_dict),
        transform_normalize.s(),
        transform_entities.s(),
        transform_dedupe.s(),
        transform_minimize.s(),
        transform_confidence.s(),
        load.s(),
        build_person_graph.s(),
        trigger_rag_ingestion.s(),
    ).apply_async()
