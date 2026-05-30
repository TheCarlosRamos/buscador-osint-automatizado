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

import asyncio
from typing import Any

import structlog

from database.connection import SessionLocal
from database.models import Dossier
from src.core.celery_app import app
from src.dossier.pdf_renderer import render_dossier_pdf
from src.dossier.service import (
    DossierAlreadyExistsError,
    DossierError,
    UnknownDossierError,
    attach_generated_pdf_to_dossier,
    create_dossier,
    get_revision_filters,
    preparar_dados_para_relatorio,
)
from src.dossier.target_resolution import resolve_investigation_display_name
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
) -> dict[str, Any]:
    """Build + persist + publish the dossier lifecycle for one search.

    Returns a small dict for Celery's result backend so a caller (e.g.
    a chained follow-up task) can pick up the new ``dossier_id`` without
    re-querying the DB.
    """
    publisher = _get_publisher()
    session = SessionLocal()
    try:
        data = preparar_dados_para_relatorio(session, search_id)
        data["rag_dossie"] = _compile_rag_dossie_for_pdf(data)
        pdf_bytes = render_dossier_pdf(data)

        dossier = create_dossier(
            session,
            id_busca=search_id,
            id_gerado_por=requested_by_user_id,
            arquivo_bytes=pdf_bytes,
            classificacao=classification,
            publisher=publisher,
        )
        # Issue #65: transition the row out of DRAFT so the list/detail
        # endpoints surface ``status="completed"`` to the frontend. The
        # transition lives here (not in ``create_dossier``) because
        # ``DRAFT`` is the row's true state until the worker confirms
        # the bytes landed in MinIO.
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
            },
        )
        return {"dossier_id": dossier.id, "search_id": search_id}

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


@app.task(
    name="src.queue.dossier.generate_dossier_revision",
    bind=True,
    autoretry_for=(),
)
def generate_dossier_revision(self, dossier_id: int) -> dict[str, Any]:
    """Build the PDF bytes for a pre-created dossier revision row."""
    publisher = _get_publisher()
    session = SessionLocal()
    try:
        dossier = session.get(Dossier, dossier_id)
        if dossier is None:
            raise UnknownDossierError(f"dossier id={dossier_id} not found")

        excluded_evidence_ids, excluded_result_ids = get_revision_filters(dossier)
        revision_metadata = dossier.revision_metadata or {}
        data = preparar_dados_para_relatorio(
            session,
            dossier.search_id,
            excluded_evidence_ids=excluded_evidence_ids,
            excluded_result_ids=excluded_result_ids,
            revision_justification=revision_metadata.get("justification"),
        )
        data["dossier_version"] = 2 if revision_metadata.get("parent_dossier_id") else 1
        data["rag_dossie"] = _compile_rag_dossie_for_pdf(
            data,
            excluded_evidence_ids=excluded_evidence_ids,
        )
        pdf_bytes = render_dossier_pdf(data)

        attach_generated_pdf_to_dossier(session, dossier=dossier, arquivo_bytes=pdf_bytes)
        dossier.status = "FINAL"
        session.flush()
        session.commit()

        requested_by_user_id = _requested_by_user_id(dossier)
        publish_event(
            publisher,
            event_type=EventType.DOSSIER_GENERATION_COMPLETED,
            search_id=dossier.search_id,
            dossier_id=dossier.id,
            user_id=requested_by_user_id,
            details={
                "classification": dossier.classification,
                "size_bytes": dossier.size_bytes,
                "sha256": dossier.sha256,
                "parent_dossier_id": dossier.parent_dossier_id,
            },
        )
        return {"dossier_id": dossier.id, "search_id": dossier.search_id}

    except DossierError as exc:
        session.rollback()
        search_id, requested_by_user_id = _restore_revision_parent(session, dossier_id)
        publish_event(
            publisher,
            event_type=EventType.DOSSIER_GENERATION_FAILED,
            search_id=search_id,
            dossier_id=dossier_id,
            user_id=requested_by_user_id,
            details={"error": str(exc), "type": type(exc).__name__},
        )
        raise
    except Exception as exc:
        session.rollback()
        search_id, requested_by_user_id = _restore_revision_parent(session, dossier_id)
        logger.exception("dossier_revision_task_unexpected_failure", dossier_id=dossier_id)
        publish_event(
            publisher,
            event_type=EventType.DOSSIER_GENERATION_FAILED,
            search_id=search_id,
            dossier_id=dossier_id,
            user_id=requested_by_user_id,
            details={"error": str(exc)[:512], "type": type(exc).__name__},
        )
        raise
    finally:
        session.close()


@app.task(
    name="src.queue.dossier.regenerate_approved_dossier_pdf",
    bind=True,
    autoretry_for=(),
)
def regenerate_approved_dossier_pdf(self, dossier_id: int) -> dict[str, Any]:
    """Re-render the PDF for an approved dossier so it shows 'APROVADO' on the cover.

    Updates the existing dossier row in-place (no new version). The renderer
    detects the approval metadata via revision_metadata['approval'] and
    substitutes the classification banner with an approval stamp.
    """
    publisher = _get_publisher()
    session = SessionLocal()
    _search_id: int = 0
    _user_id: int | None = None
    try:
        dossier = session.get(Dossier, dossier_id)
        if dossier is None:
            raise UnknownDossierError(f"dossier id={dossier_id} not found")

        _search_id = dossier.search_id
        _user_id = _requested_by_user_id(dossier)

        excluded_evidence_ids, excluded_result_ids = get_revision_filters(dossier)
        data = preparar_dados_para_relatorio(
            session,
            dossier.search_id,
            excluded_evidence_ids=excluded_evidence_ids,
            excluded_result_ids=excluded_result_ids,
        )
        # Pass approval metadata so the renderer can render the APROVADO stamp.
        data["approval_metadata"] = (dossier.revision_metadata or {}).get("approval")
        data["rag_dossie"] = _compile_rag_dossie_for_pdf(data)
        pdf_bytes = render_dossier_pdf(data)

        attach_generated_pdf_to_dossier(session, dossier=dossier, arquivo_bytes=pdf_bytes)
        session.flush()
        session.commit()

        publish_event(
            publisher,
            event_type=EventType.DOSSIER_GENERATION_COMPLETED,
            search_id=_search_id,
            dossier_id=dossier.id,
            user_id=_user_id,
            details={
                "classification": dossier.classification,
                "size_bytes": dossier.size_bytes,
                "sha256": dossier.sha256,
                "phase": "approval_pdf_regenerated",
            },
        )
        return {"dossier_id": dossier.id, "search_id": _search_id}

    except Exception as exc:
        session.rollback()
        logger.exception("dossier_approval_regen_failed", dossier_id=dossier_id)
        publish_event(
            publisher,
            event_type=EventType.DOSSIER_GENERATION_FAILED,
            search_id=_search_id,
            dossier_id=dossier_id,
            user_id=_user_id or 0,
            details={"error": str(exc)[:512], "type": type(exc).__name__},
        )
        raise
    finally:
        session.close()


def _compile_rag_dossie_for_pdf(
    data: dict[str, Any],
    *,
    excluded_evidence_ids: list[int] | None = None,
) -> dict[str, Any]:
    """Request the RAG dossier payload used by the PDF summary/RF06 sections."""
    search = data.get("search") or {}
    search_id = search.get("id")
    inquiry_id = search.get("inquiry_id")
    alvo_id = f"search_{search_id}" if search_id is not None else None
    if not alvo_id or inquiry_id is None:
        return {
            "status": "skipped",
            "reason": "search_without_rag_target",
            "alvo_id": alvo_id,
            "inquiry_id": inquiry_id,
        }

    target_name = resolve_investigation_display_name(
        criteria=data.get("criteria"),
        persons=data.get("persons"),
        legacy_query=search.get("query"),
    )
    try:
        return asyncio.run(
            _new_rag_dossie_compiler().compile(
                alvo_id=alvo_id,
                inquiry_id=int(inquiry_id),
                target_name=target_name,
                include_explanations=False,
                include_post_explanations=False,
                include_summary=True,
                post_explanation_limit=0,
                excluded_evidence_ids=excluded_evidence_ids or [],
            )
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "dossier_rag_enrichment_failed",
            search_id=search_id,
            inquiry_id=inquiry_id,
            alvo_id=alvo_id,
            error=str(exc),
        )
        return {
            "status": "unavailable",
            "reason": exc.__class__.__name__,
            "alvo_id": alvo_id,
            "inquiry_id": inquiry_id,
        }


def _new_rag_dossie_compiler() -> Any:
    """Instantiate the RAG compiler lazily so API dispatch import stays light."""
    from src.rag.services.dossie import DossieCompiler  # noqa: PLC0415

    return DossieCompiler()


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
    try:
        existing = (
            session.query(Dossier).filter(Dossier.search_id == search_id, Dossier.is_latest_version.is_(True)).first()
        )
        if existing is not None and existing.status == "DRAFT":
            existing.status = "REVOKED"
            session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("dossier_status_revoked_transition_failed", search_id=search_id, error=str(exc))


def _restore_revision_parent(session, dossier_id: int) -> tuple[int | None, int | None]:
    """Best-effort rollback to the previous latest dossier after revision failure."""
    try:
        dossier = session.get(Dossier, dossier_id)
        if dossier is None:
            return None, None

        requested_by_user_id = _requested_by_user_id(dossier)
        search_id = dossier.search_id
        parent_id = dossier.parent_dossier_id

        dossier.status = "REVOKED"
        dossier.is_latest_version = False

        if parent_id is not None:
            parent = session.get(Dossier, parent_id)
            if parent is not None:
                parent.status = "FINAL"
                parent.is_latest_version = True

        session.commit()
        return search_id, requested_by_user_id
    except Exception as exc:  # noqa: BLE001
        logger.warning("dossier_revision_parent_restore_failed", dossier_id=dossier_id, error=str(exc))
        return None, None


def _requested_by_user_id(dossier: Dossier) -> int | None:
    metadata = dossier.revision_metadata or {}
    raw = metadata.get("requested_by_user_id")
    return int(raw) if raw is not None else dossier.generated_by
