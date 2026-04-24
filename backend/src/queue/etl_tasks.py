"""Chained Celery ETL tasks.

Pipeline: extract → transform_normalize → transform_entities → transform_dedupe
         → transform_minimize → transform_confidence → load

State is a JSON-serializable dict passed from stage to stage. Only `load`
touches the database — transforms are pure, so they're trivially testable
without Postgres.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from datetime import UTC, datetime
from typing import Any

import structlog
from celery import chain
from database.connection import SessionLocal
from database.models import AuditLog, Evidence, Person
from pydantic import ValidationError
from storage.services import fazer_upload_evidencia

from src.core.celery_app import app
from src.etl import confidence, dedupe, entities, minimize, normalize
from src.etl.schemas import ScraperResult
from src.queue.etl_base import BaseETLTask

logger = structlog.get_logger(__name__)


def _audit(state: dict[str, Any], action: str, payload: dict[str, Any]) -> None:
    state.setdefault("stage_audit", []).append(
        {
            "action": action,
            "payload": payload,
            "at": datetime.now(UTC).isoformat(),
        }
    )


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
        raise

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

        sha256 = hashlib.sha256(raw).hexdigest()
        try:
            storage_path = fazer_upload_evidencia(result.search_id, media.filename, raw)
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
                "storage_path": storage_path,
                "sha256": sha256,
                "content_type": media.content_type,
                "filename": media.filename,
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
        found = {"emails": [], "phones": [], "cpfs": [], "cnpjs": [], "urls": [], "dates": []}

    persons = state.get("persons") or []
    if not persons and (found["phones"] or found["emails"]):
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
        evidence_ids: list[int] = []
        for ref in state.get("evidence_refs", []):
            ev = Evidence(
                search_id=search_id,
                source=state.get("source", ""),
                source_url=state.get("source_url", ""),
                storage_path=ref["storage_path"],
                sha256=ref["sha256"],
                content_type=ref["content_type"],
            )
            session.add(ev)
            session.flush()
            evidence_ids.append(ev.id)

        person_ids: list[int] = []
        for person in state.get("persons", []):
            person_ids.append(_upsert_person(session, search_id, person))

        for entry in state.get("stage_audit", []):
            session.add(
                AuditLog(
                    search_id=search_id,
                    actor="system:etl",
                    action=entry["action"],
                    entity_type="Search",
                    entity_id=str(search_id),
                    payload={**entry["payload"], "at": entry["at"]},
                )
            )
        session.add(
            AuditLog(
                search_id=search_id,
                actor="system:etl",
                action="etl.load",
                entity_type="Search",
                entity_id=str(search_id),
                payload={"evidence_ids": evidence_ids, "person_ids": person_ids},
            )
        )
        session.commit()
        return {
            "search_id": search_id,
            "evidence_ids": evidence_ids,
            "person_ids": person_ids,
        }
    except Exception as exc:
        session.rollback()
        logger.error("etl_load_failed", error=str(exc), search_id=state.get("search_id"))
        self.retry_with_backoff(exc)
        raise
    finally:
        session.close()


def _upsert_person(session, search_id: int, person: dict[str, Any]) -> int:
    dedup_key = person.get("name_dedup_key") or normalize.name_dedup_key(person.get("full_name", ""))
    existing: Person | None = None
    if dedup_key:
        existing = (
            session.query(Person)
            .filter(Person.search_id == search_id, Person.name_dedup_key == dedup_key)
            .first()
        )

    if existing is None:
        row = Person(
            search_id=search_id,
            full_name_normalized=person.get("full_name", ""),
            name_dedup_key=dedup_key,
            names_aliases=person.get("aliases", []),
            phones=person.get("phones", []),
            emails=person.get("emails", []),
            addresses=person.get("addresses", []),
            extras=person.get("extras", {}),
            confidence_score=float(person.get("confidence_score", 0.0)),
        )
        session.add(row)
        session.flush()
        return row.id

    existing.names_aliases = _union(existing.names_aliases, person.get("aliases", []))
    existing.phones = _union(existing.phones, person.get("phones", []))
    existing.emails = _union(existing.emails, person.get("emails", []))
    existing.addresses = _union(existing.addresses, person.get("addresses", []))
    existing.extras = {**(existing.extras or {}), **person.get("extras", {})}
    new_score = float(person.get("confidence_score", 0.0))
    if new_score > float(existing.confidence_score):
        existing.confidence_score = new_score
    session.flush()
    return existing.id


def _union(a: list | None, b: list | None) -> list:
    seen: dict[Any, None] = {}
    for item in (*(a or []), *(b or [])):
        if item not in seen:
            seen[item] = None
    return list(seen.keys())


def run_pipeline(scraper_result_dict: dict[str, Any]) -> Any:
    """Public entrypoint: enqueues the full chain.

    Callers enqueue with `run_pipeline(result.model_dump(mode='json'))`
    and receive a Celery AsyncResult.
    """
    return chain(
        extract.s(scraper_result_dict),
        transform_normalize.s(),
        transform_entities.s(),
        transform_dedupe.s(),
        transform_minimize.s(),
        transform_confidence.s(),
        load.s(),
    ).apply_async()
