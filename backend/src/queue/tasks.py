"""Celery tasks for periodic maintenance.

These tasks are referenced by Celery Beat schedule entries in `src.queue.beat_schedules`.
They must exist and be registered, otherwise Celery Beat will raise `NotRegistered` on every tick.
"""

from __future__ import annotations

import os

import redis as redis_lib
import structlog
from celery import shared_task

from src.core.config import RedisSettings
from src.queue.health import check_queue_depths, check_redis_health
from src.queue.monitoring import update_queue_depths

logger = structlog.get_logger(__name__)


def _get_redis_client() -> redis_lib.Redis:
    settings = RedisSettings()
    return redis_lib.from_url(settings.url, decode_responses=True)


@shared_task(name="src.queue.tasks.health_check_scrapers")
def health_check_scrapers() -> dict[str, object]:
    """Periodic health check for Redis + queue depths.

    Kept lightweight: probes Redis and updates Prometheus gauges.
    """
    client = _get_redis_client()

    redis_health = check_redis_health(client)
    depths = check_queue_depths(client)

    # Best-effort metrics update: should never crash the Beat tick.
    try:
        update_queue_depths(client)
    except Exception as exc:  # noqa: BLE001
        logger.warning("queue_metrics_update_failed", error=str(exc))

    logger.info(
        "periodic_health_check_completed",
        redis=redis_health,
        queue_depths=depths,
    )
    return {"redis": redis_health, "queue_depths": depths}


@shared_task(name="src.queue.tasks.data_retention_purge")
def data_retention_purge() -> dict[str, object]:
    """Periodic retention purge — see :mod:`src.lifecycle.pruning` (#79).

    Runs the three pruning routines (temporary_collection_results, user_sessions,
    data_exports) inside a single SQLAlchemy session. Storage-side deletes for
    data_exports use the existing SeaweedFS client; the bucket name is read from
    ``EXPORTS_BUCKET`` (defaults to ``osint-exports``).
    """
    from database.connection import SessionLocal  # noqa: PLC0415
    from src.lifecycle import run_all  # noqa: PLC0415

    bucket = os.environ.get("EXPORTS_BUCKET", "osint-exports")
    s3_client = None
    try:
        from storage.client import get_s3_client  # noqa: PLC0415

        s3_client = get_s3_client()
    except Exception as exc:  # noqa: BLE001
        logger.warning("pruning.s3_client_unavailable", error=str(exc))

    with SessionLocal() as session:
        summary = run_all(session, s3_client=s3_client, bucket=bucket)
    logger.info("data_retention_purge_completed", **{k: str(v) for k, v in summary.items()})
    return summary
