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
    # Headed Chromium tasks are RAM-heavy. The Celery default
    # (prefetch_multiplier=4) reserves up to 4×concurrency tasks per
    # worker, staging that many browsers ahead of capacity and OOMing the
    # host under concurrent searches (#375). Reserve only what is actively
    # running. Safe because ``BaseScraperTask`` is ``acks_late=True`` — an
    # OOM-killed task is redelivered, not lost.
    worker_prefetch_multiplier=1,
    task_acks_late=True,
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
       ``@scraper_plugin`` decorator fires (full registry, including
       residential-only plugins — keeps tests + future env flips simple).
    2. For each plugin returned by ``list_active_plugins()`` (filters out
       ``requires_residential_proxy=True`` plugins until
       ``RESIDENTIAL_PROXY_ENABLED=true`` — see #198), POST to
       ``/api/internal/sources/{name}`` so a corresponding ``Source`` row
       exists. Idempotent — existing rows are no-ops.

    Registration is best-effort: if the backend is unreachable on cold
    start, the worker still serves tasks and registration is retried on
    the next boot.
    """
    from workers.shared.registry import discover_plugins, list_active_plugins  # noqa: PLC0415
    from workers.shared.telemetry_client import ensure_source_registered  # noqa: PLC0415

    plugins = discover_plugins()
    active = list_active_plugins()
    skipped = sorted(set(plugins) - set(active))
    logger.info(
        "workers_boot",
        plugin_count=len(plugins),
        active_count=len(active),
        plugins=sorted(plugins),
        skipped_residential_only=skipped,
    )

    for name in sorted(active):
        cls = active[name]
        # Mirror the plugin's ``@scraper_plugin`` class metadata onto
        # the backend's ``Source`` row (#197) so the orchestration
        # fan-out can filter sources in pure SQL.
        ensure_source_registered(
            source_name=name,
            supports=list(cls.supports),
            requires_role=cls.requires_role,
            needs_browser=cls.needs_browser,
            requires_residential_proxy=cls.requires_residential_proxy,
        )
