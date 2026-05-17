"""Celery tasks for periodic maintenance.

These tasks are referenced by Celery Beat schedule entries in `src.queue.beat_schedules`.
They must exist and be registered, otherwise Celery Beat will raise `NotRegistered` on every tick.
"""

from __future__ import annotations

import os

import redis as redis_lib
import structlog
from celery import shared_task

from src.core.config import RedisSettings, SIEMSettings
from src.observability.wazuh import WazuhEmitter
from src.queue.health import check_queue_depths, check_redis_health
from src.queue.monitoring import update_queue_depths

logger = structlog.get_logger(__name__)

# Sliding-window history per queue: list of recent depths, newest first.
# Stored in Redis to survive worker restarts; bounded to SIEM_QUEUE_GROWTH_TICKS
# entries via LTRIM with a 1h TTL so a flushed Redis recovers gracefully.
_QUEUE_DEPTH_HISTORY_KEY_PREFIX = "queue_depth_history:"
_QUEUE_DEPTH_HISTORY_TTL_SECONDS = 3600


def _get_redis_client() -> redis_lib.Redis:
    settings = RedisSettings()
    return redis_lib.from_url(settings.url, decode_responses=True)


def _is_monotonically_growing(history: list[int]) -> bool:
    """Newest-first list. ``True`` when each newer reading is >= the older one."""
    return all(history[i] >= history[i + 1] for i in range(len(history) - 1))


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


# Retention window for ``scraper_health_history``. 90d is the upper bound the
# issue suggests; longer ranges aren't worth the row count (~260k at 5-min
# cadence × 10 sources × 90d) and shorter would defeat the "are we getting
# worse over time?" question the dashboard exists to answer.
SCRAPER_HEALTH_HISTORY_RETENTION_DAYS = 90


def sample_scraper_health_session(session) -> dict[str, int]:
    """Pure-function sampler — snapshot ``Source`` telemetry into history (#189).

    Returns ``{"sampled": ..., "skipped": ...}``. Caller is responsible for
    committing the session; we only ``add()`` rows here so unit tests can
    inspect the state pre-commit if needed.

    Skips sources whose ``last_check_at`` is NULL — a never-scraped source
    has no telemetry to record, so a sample would be all-NULLs and add
    noise to the history chart.
    """
    from sqlalchemy import select  # noqa: PLC0415

    from database.models import ScraperHealthHistory, Source  # noqa: PLC0415

    sampled = 0
    skipped = 0
    rows = list(session.execute(select(Source)).scalars())
    for src in rows:
        if src.last_check_at is None:
            skipped += 1
            continue
        session.add(
            ScraperHealthHistory(
                source_id=src.id,
                health_status=src.health_status,
                success_rate=src.success_rate,
                avg_latency_ms=src.avg_latency_ms,
                last_failure_reason=src.last_failure_reason,
            )
        )
        sampled += 1
    return {"sampled": sampled, "skipped": skipped}


def prune_scraper_health_history_session(session, *, cutoff) -> int:
    """Pure-function prune — delete history rows older than ``cutoff``.

    Returns the deleted row count. Caller commits.
    """
    from sqlalchemy import delete  # noqa: PLC0415

    from database.models import ScraperHealthHistory  # noqa: PLC0415

    result = session.execute(delete(ScraperHealthHistory).where(ScraperHealthHistory.sampled_at < cutoff))
    return int(result.rowcount or 0)


@shared_task(name="src.queue.tasks.sample_scraper_health")
def sample_scraper_health() -> dict[str, int]:
    """Snapshot live ``Source`` telemetry into ``scraper_health_history`` (#189).

    Runs every 5 minutes via Beat. Thin Celery wrapper around
    :func:`sample_scraper_health_session`.
    """
    from database.connection import SessionLocal  # noqa: PLC0415

    with SessionLocal() as session:
        summary = sample_scraper_health_session(session)
        session.commit()

    logger.info("sample_scraper_health_completed", **summary)
    return summary


@shared_task(name="src.queue.tasks.prune_scraper_health_history")
def prune_scraper_health_history() -> dict[str, int]:
    """Drop ``scraper_health_history`` rows older than 90 days (#189).

    Daily at 03:15 UTC — off-peak vs. the 02:00 retention purge and the
    03:00 TSA expiry monitor. Thin Celery wrapper around
    :func:`prune_scraper_health_history_session`.
    """
    from datetime import UTC, datetime, timedelta  # noqa: PLC0415

    from database.connection import SessionLocal  # noqa: PLC0415

    cutoff = datetime.now(UTC) - timedelta(days=SCRAPER_HEALTH_HISTORY_RETENTION_DAYS)
    with SessionLocal() as session:
        deleted = prune_scraper_health_history_session(session, cutoff=cutoff)
        session.commit()

    logger.info("prune_scraper_health_history_completed", deleted=deleted, cutoff=cutoff.isoformat())
    return {"deleted": deleted}


@shared_task(name="src.queue.tasks.dispatch_pending_emails")
def dispatch_pending_emails() -> dict[str, int]:
    """Drain the email-notification outbox (#215).

    Runs every 30s via Beat. Thin Celery wrapper around
    :func:`src.notification.dispatcher.dispatch_pending_emails_session`.
    Per-row commits are handled inside the session helper so a single
    bad recipient doesn't block the rest of the batch.
    """
    from database.connection import SessionLocal  # noqa: PLC0415
    from src.notification.dispatcher import (  # noqa: PLC0415
        build_transport,
        dispatch_pending_emails_session,
        resolve_smtp_credentials,
    )

    creds = resolve_smtp_credentials()
    transport = build_transport(creds)
    with SessionLocal() as session:
        summary = dispatch_pending_emails_session(
            session,
            transport=transport,
            from_address=creds.from_address,
        )

    logger.info("dispatch_pending_emails_completed", **summary)
    return summary


@shared_task(name="src.queue.tasks.monitor_queue_depth_growth")
def monitor_queue_depth_growth() -> dict[str, object]:
    """Trip a Wazuh alert when a queue stays above threshold and keeps growing (#148).

    Each tick: read every known queue's current depth, append it to a Redis
    list (newest at head, capped at ``SIEM_QUEUE_GROWTH_TICKS`` entries), and
    if the full window is at-or-above ``SIEM_QUEUE_DEPTH_THRESHOLD`` AND
    monotonically non-decreasing, emit a ``queue_depth_growth`` event via the
    Wazuh emitter.
    """
    settings = SIEMSettings()
    client = _get_redis_client()
    depths = check_queue_depths(client)
    emitter = WazuhEmitter(settings)
    fired: list[str] = []
    window = settings.queue_growth_ticks
    threshold = settings.queue_depth_threshold

    for queue, depth in depths.items():
        if depth < 0:  # check_queue_depths returns -1 on Redis error per queue
            continue
        key = f"{_QUEUE_DEPTH_HISTORY_KEY_PREFIX}{queue}"
        client.lpush(key, depth)
        client.ltrim(key, 0, window - 1)
        client.expire(key, _QUEUE_DEPTH_HISTORY_TTL_SECONDS)

        history = [int(x) for x in client.lrange(key, 0, -1)]
        if len(history) < window:
            continue
        if all(d >= threshold for d in history) and _is_monotonically_growing(history):
            growth_rate = (history[0] - history[-1]) / window
            try:
                emitter.emit_queue_depth_growth(
                    queue_name=queue,
                    depth=depth,
                    ticks_above_threshold=len(history),
                    growth_rate=growth_rate,
                )
                fired.append(queue)
            except Exception as exc:  # noqa: BLE001
                # Wazuh emitter promises "never raises" but defend in depth —
                # one bad emit must not stop us from evaluating the other queues.
                logger.warning("queue_depth_alert_emit_failed", queue=queue, error=str(exc))

    logger.info("monitor_queue_depth_growth_completed", depths=depths, alerts_fired=fired)
    return {"depths": depths, "alerts_fired": fired}
