"""Celery worker for dossier generation — issue #88.

Runs the heavy half of the ``POST /api/dossiers`` flow out of the request
path. The HTTP endpoint already audited the request and published
``DOSSIER_GENERATION_STARTED``; this task consumes the data via
:func:`src.dossier.service.preparar_dados_para_relatorio`, asks the (still
stubbed — #17) PDF renderer for bytes, persists the row via
:func:`src.dossier.service.create_dossier`, and emits the matching
``DOSSIER_GENERATION_COMPLETED`` / ``DOSSIER_GENERATION_FAILED`` event.

Failure-event semantics: any exception inside the task path publishes
``DOSSIER_GENERATION_FAILED`` *before* the exception is re-raised, so SSE
subscribers see a terminal event regardless of whether the worker retries.
The audit trail is the source of truth — events are opportunistic.

Until #17 lands the real renderer, :func:`_render_placeholder_pdf` returns
a minimal RFC 1.4 PDF document with the dossier metadata as the only
content. Marked with a ``TODO(issue-#17)`` so a grep on issue # surfaces
the exact line to swap.
"""

from __future__ import annotations

from typing import Any

import structlog

from database.connection import SessionLocal
from src.core.celery_app import app
from src.dossier.service import (
    DossierAlreadyExistsError,
    DossierError,
    create_dossier,
    preparar_dados_para_relatorio,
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


def _render_placeholder_pdf(data: dict[str, Any]) -> bytes:
    """Return a minimal valid PDF document carrying the search id.

    TODO(issue-#17): replace with the real PDF renderer that consumes
    the full ``preparar_dados_para_relatorio`` payload. Keeping the byte
    output deterministic for tests means the SHA-256 in the persisted
    row is reproducible across runs.
    """
    search_id = data["search"]["id"]
    body = (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n"
        + f"4 0 obj << /SearchId {search_id} >> endobj\n".encode()
        + b"trailer << /Root 1 0 R >>\n%%EOF\n"
    )
    return body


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
        pdf_bytes = _render_placeholder_pdf(data)

        dossier = create_dossier(
            session,
            id_busca=search_id,
            id_gerado_por=requested_by_user_id,
            arquivo_bytes=pdf_bytes,
            classificacao=classification,
            publisher=publisher,
        )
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
