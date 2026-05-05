"""Celery application instance for the workers tier.

Issues #23, #24. The worker boots Celery, then triggers
:func:`workers.shared.registry.discover_plugins` so every plugin module
under ``workers.scrapers`` is imported (and its ``@scraper_plugin``
side-effect populates the registry) before the first task lands.

Usage:
    celery -A workers.celery_app worker -Q scrapers --loglevel=info
"""

from __future__ import annotations

import os

import structlog
from celery import Celery
from celery.signals import worker_init

logger = structlog.get_logger(__name__)

_BROKER_URL = os.environ.get("REDIS_URL") or os.environ.get("CELERY_BROKER_URL", "redis://localhost:6379/0")
_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", _BROKER_URL)

app = Celery("buscador_osint_workers")

app.conf.update(
    broker_url=_BROKER_URL,
    result_backend=_RESULT_BACKEND,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_track_started=True,
    worker_hijack_root_logger=False,
    task_default_queue="scrapers",
    # Browser-fallback plugins (``needs_browser=True``) are routed by the
    # dispatcher to a dedicated queue served by the headed image (#24).
    task_routes={
        "workers.scrapers.*headed*": {"queue": "scrapers-headed"},
    },
)

# The ``run_scraper_plugin`` task lives in ``workers.shared.scraper_task``
# and is auto-discovered alongside any future ``workers.*.tasks`` modules.
app.autodiscover_tasks(["workers", "workers.shared"], related_name="scraper_task")
app.autodiscover_tasks(["workers"])


@worker_init.connect
def _bootstrap_plugins(**_: object) -> None:
    """Import every plugin module + register each plugin name with the backend.

    1. ``discover_plugins()`` walks ``workers.scrapers`` so every
       ``@scraper_plugin`` decorator fires.
    2. For each registered name, POST to ``/api/internal/sources/{name}``
       so a corresponding ``Source`` row exists. Idempotent — existing rows
       are no-ops.

    Registration is best-effort: if the backend is unreachable on cold
    start, the worker still serves tasks and registration is retried on
    the next boot.
    """
    from workers.shared.registry import discover_plugins  # noqa: PLC0415
    from workers.shared.telemetry_client import ensure_source_registered  # noqa: PLC0415

    plugins = discover_plugins()
    logger.info("workers_boot", plugin_count=len(plugins), plugins=sorted(plugins))

    for name in sorted(plugins):
        ensure_source_registered(source_name=name)
