"""Celery beat task that flips stuck searches to ``partial`` (#21 §4).

Runs periodically (default every 60s — wire into ``beat_schedules`` once
this lands). For every search whose ``Search.status`` is still
``running`` or ``dispatched`` AND whose ``created_at`` is older than the
configured ``scraper_timeout_seconds``, the watchdog calls
:func:`handle_partial_completion` so the row transitions to ``partial``
and a ``SEARCH_COMPLETED`` event hits the SSE stream. Idempotent: a
``partial`` row is never demoted, and the watchdog re-runs without
double-publishing.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from celery import shared_task
from sqlalchemy import select

from database.connection import SessionLocal
from database.models import Search
from src.core.config import OrchestrationSettings
from src.events.kafka import KafkaEventPublisher
from src.orchestration.service import handle_partial_completion

logger = structlog.get_logger(__name__)


# Lazy module-level publisher mirrors the pattern from
# :mod:`src.queue.etl_tasks`. Workers run in their own process so they
# can't share ``app.state.kafka_publisher``.
_publisher: KafkaEventPublisher | None = None


def _get_publisher() -> KafkaEventPublisher | None:
    global _publisher
    if _publisher is not None:
        return _publisher
    try:
        _publisher = KafkaEventPublisher()
    except Exception as exc:  # noqa: BLE001
        logger.warning("watchdog_publisher_init_failed", error=str(exc))
        return None
    return _publisher


@shared_task(name="src.orchestration.scan_timeouts")
def scan_timeouts() -> dict[str, Any]:
    """Find stuck searches and flip them to ``partial``.

    Returns a small dict (count of rows considered, count flipped) so
    Celery's result backend has something useful to log when the task
    fires.
    """
    settings = OrchestrationSettings()
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.scraper_timeout_seconds)
    publisher = _get_publisher()

    session = SessionLocal()
    flipped: list[int] = []
    try:
        stmt = select(Search).where(
            Search.status.in_(("running", "dispatched")),
            Search.created_at < cutoff,
        )
        candidates = list(session.execute(stmt).scalars())
        for search in candidates:
            updated = handle_partial_completion(
                session,
                search.id,
                publisher=publisher,
                timeout_seconds=settings.scraper_timeout_seconds,
            )
            if updated is not None:
                flipped.append(search.id)
        session.commit()
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        logger.error("watchdog_scan_failed", error=str(exc))
        raise
    finally:
        session.close()

    if flipped:
        logger.info(
            "watchdog_partial_completion_applied",
            count=len(flipped),
            search_ids=flipped,
            timeout_seconds=settings.scraper_timeout_seconds,
        )
    return {
        "candidates": len(candidates) if "candidates" in dir() else 0,
        "flipped": len(flipped),
    }
