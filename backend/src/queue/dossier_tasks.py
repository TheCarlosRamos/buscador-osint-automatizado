"""Celery worker for dossier generation — issue #88.

Runs the heavy half of the ``POST /api/dossiers`` flow out of the request
path. The HTTP endpoint already audited the request and published
``DOSSIER_GENERATION_STARTED``; this task consumes the data via
:func:`src.dossier.service.preparar_dados_para_relatorio`, hands it to
:func:`src.dossier.pdf_renderer.render_dossier_pdf`, persists the row via
:func:`src.dossier.service.create_dossier`, and emits the matching
``DOSSIER_GENERATION_COMPLETED`` / ``DOSSIER_GENERATION_FAILED`` event.

Failure-event semantics: any exception inside the task path publishes
``DOSSIER_GENERATION_FAILED`` *before* the exception is re-raised, so SSE
subscribers see a terminal event regardless of whether the worker retries.
The audit trail is the source of truth — events are opportunistic.
"""

from __future__ import annotations

from typing import Any

import structlog

from database.connection import SessionLocal
from src.core.celery_app import app
from src.dossier.pdf_renderer import render_dossier_pdf
from src.dossier.service import (
    DossierAlreadyExistsError,
    DossierError,
    create_dossier,
    preparar_dados_para_relatorio,
    supersede_previous_version,
    validate_revision_request,
)
from src.events import EventType, publish_event
from src.events.kafka import KafkaEventPublisher

logger = structlog.get_logger(__name__)


# Lazy module-level publisher — same pattern as :mod:`src.queue.etl_tasks`.
# ``Producer`` is thread-safe per librdkafka so a single instance handles
# the worker's lifetime; ``None`` means the broker is unreachable, in
# which case we degrade gracefully (audit log still records everything).
_publisher: KafkaEventPublisher | None = None


def _get_publisher() -> KafkaEventPublisher | None:
    global _publisher
    if _publisher is not None:
        return _publisher
    try:
        _publisher = KafkaEventPublisher()
    except Exception as exc:  # noqa: BLE001
        logger.warning("dossier_publisher_init_failed", error=str(exc))
        return None
    return _publisher


@app.task(
    name="src.queue.dossier.generate_dossier",
    bind=True,
    autoretry_for=(),  # we handle failure events explicitly; no auto-retry
)
def generate_dossier(
    self,
    search_id: int,
    requested_by_user_id: int,
    classification: str,
    omitted_evidence_ids: list[int] | None = None,
    omitted_collection_result_ids: list[int] | None = None,
    revision_justification: str | None = None,
    supersedes_dossier_id: int | None = None,
) -> dict[str, Any]:
    """Build + persist + publish the dossier lifecycle for one search.

    Returns a small dict for Celery's result backend so a caller (e.g.
    a chained follow-up task) can pick up the new ``dossier_id`` without
    re-querying the DB.
    """
    publisher = _get_publisher()
    session = SessionLocal()
    try:
        omitted_evidence_ids = sorted(set(omitted_evidence_ids or []))
        omitted_collection_result_ids = sorted(set(omitted_collection_result_ids or []))

        previous_dossier = None
        if supersedes_dossier_id is not None:
            from database.models import Dossier  # noqa: PLC0415

            previous_dossier = session.get(Dossier, supersedes_dossier_id)
            if previous_dossier is None:
                raise DossierError(f"superseded_dossier_not_found:{supersedes_dossier_id}")
            validate_revision_request(
                session,
                dossier=previous_dossier,
                justification=revision_justification or "",
                omitted_evidence_ids=omitted_evidence_ids,
                omitted_collection_result_ids=omitted_collection_result_ids,
            )

        data = preparar_dados_para_relatorio(
            session,
            search_id,
            omitted_evidence_ids=set(omitted_evidence_ids),
            omitted_collection_result_ids=set(omitted_collection_result_ids),
            revision_justification=revision_justification,
        )
        pdf_bytes = render_dossier_pdf(data)

        if previous_dossier is not None:
            # PostgreSQL enforces exactly one latest dossier per search via
            # a partial unique index. Free the slot before inserting V2; the
            # surrounding transaction rolls this back if the new row fails.
            previous_dossier.is_latest_version = False
            previous_dossier.status = "SUPERSEDED"
            session.flush()

        dossier = create_dossier(
            session,
            id_busca=search_id,
            id_gerado_por=requested_by_user_id,
            arquivo_bytes=pdf_bytes,
            classificacao=classification,
            publisher=publisher,
            allow_revision=supersedes_dossier_id is not None,
            supersedes_dossier_id=supersedes_dossier_id,
            revision_metadata={
                "justification": revision_justification,
                "omitted_evidence_ids": omitted_evidence_ids,
                "omitted_collection_result_ids": omitted_collection_result_ids,
            }
            if supersedes_dossier_id is not None
            else None,
        )
        # Issue #65: transition the row out of DRAFT so the list/detail
        # endpoints surface ``status="completed"`` to the frontend. The
        # transition lives here (not in ``create_dossier``) because
        # ``DRAFT`` is the row's true state until the worker confirms
        # the bytes landed in MinIO.
        if previous_dossier is not None:
            supersede_previous_version(
                session,
                previous_dossier=previous_dossier,
                new_dossier=dossier,
                requested_by_user_id=requested_by_user_id,
                justification=revision_justification or "",
                omitted_evidence_ids=omitted_evidence_ids,
                omitted_collection_result_ids=omitted_collection_result_ids,
            )
        else:
            dossier.status = "FINAL"
        session.flush()
        session.commit()

        publish_event(
            publisher,
            event_type=EventType.DOSSIER_GENERATION_COMPLETED,
            search_id=search_id,
            dossier_id=dossier.id,
            user_id=requested_by_user_id,
            details={
                "classification": classification,
                "size_bytes": dossier.size_bytes,
                "sha256": dossier.sha256,
                "version_number": dossier.version_number,
                "supersedes_dossier_id": supersedes_dossier_id,
            },
        )
        return {"dossier_id": dossier.id, "search_id": search_id, "version_number": dossier.version_number}

    except DossierAlreadyExistsError as exc:
        session.rollback()
        # 1:1 violation is a *user* error and a terminal one — surface it as
        # FAILED with the typed code so the SSE consumer can render a
        # specific message rather than a generic "something went wrong".
        publish_event(
            publisher,
            event_type=EventType.DOSSIER_GENERATION_FAILED,
            search_id=search_id,
            user_id=requested_by_user_id,
            details={
                "error": str(exc),
                "type": type(exc).__name__,
                "code": "dossier_already_exists",
            },
        )
        raise
    except DossierError as exc:
        session.rollback()
        _mark_existing_dossier_revoked(session, search_id)
        publish_event(
            publisher,
            event_type=EventType.DOSSIER_GENERATION_FAILED,
            search_id=search_id,
            user_id=requested_by_user_id,
            details={"error": str(exc), "type": type(exc).__name__},
        )
        raise
    except Exception as exc:
        session.rollback()
        _mark_existing_dossier_revoked(session, search_id)
        # Catch-all: storage failure, DB outage, render bug. The audit
        # trail and Celery's failure log are the source of truth; the
        # FAILED event is the SSE handshake.
        logger.exception("dossier_task_unexpected_failure", search_id=search_id)
        publish_event(
            publisher,
            event_type=EventType.DOSSIER_GENERATION_FAILED,
            search_id=search_id,
            user_id=requested_by_user_id,
            details={"error": str(exc)[:512], "type": type(exc).__name__},
        )
        raise
    finally:
        session.close()


def _mark_existing_dossier_revoked(session, search_id: int) -> None:
    """Best-effort transition to REVOKED on the failure path.

    The failure may have happened before ``create_dossier`` returned, in
    which case there's no row to update; or after, in which case the
    rollback above wiped any uncommitted state. We open a fresh query
    against the **post-rollback** state to find a row that survived
    (e.g. a row from a prior run colliding with this attempt) and flip
    it. Swallow any error — the FAILED event is the source of truth for
    SSE consumers.
    """
    from database.models import Dossier  # noqa: PLC0415

    try:
        existing = (
            session.query(Dossier)
            .filter(
                Dossier.search_id == search_id,
                Dossier.status == "DRAFT",
                Dossier.is_latest_version.is_(True),
            )
            .order_by(Dossier.id.desc())
            .first()
        )
        if existing is not None and existing.status == "DRAFT":
            existing.status = "REVOKED"
            session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("dossier_status_revoked_transition_failed", search_id=search_id, error=str(exc))
