"""Worker-side Celery task that wraps a plugin invocation (#23, #24).

Subclasses :class:`shared.celery.base_task.BaseScraperTask` so the retry
policy, audit hooks, and ETL dispatch from the cross-package shared/
tier all apply unchanged. Adds:

- Plugin instantiation with the singleton :class:`ProxyClient`.
- Per-task latency measurement → backend telemetry POST.

The single Celery task ``run_scraper_plugin`` is enough to dispatch any
registered plugin: orchestration calls it with ``(plugin_name, intent)``;
the task looks up the plugin in the registry and runs ``search``.
"""

from __future__ import annotations

import time
from typing import Any

import structlog
from celery import shared_task
from shared.celery.base_task import BaseScraperTask

from workers.shared.proxy_client import ProxyClient
from workers.shared.proxy_pool import ProxyPool, load_user_agents
from workers.shared.registry import get_plugin
from workers.shared.telemetry_client import report_search_scraper_status, report_telemetry

logger = structlog.get_logger(__name__)

# Process-wide singletons. The pool + client are stateless across tasks
# and constructing them per-task would burn the Vault round-trip on each
# scrape attempt.
_pool: ProxyPool | None = None
_client: ProxyClient | None = None


def _get_proxy_client() -> ProxyClient:
    global _pool, _client  # noqa: PLW0603
    if _client is None:
        _pool = ProxyPool.from_environment(ua_pool=load_user_agents())
        _client = ProxyClient(_pool)
    return _client


@shared_task(name="workers.shared.scraper_task.recover_parked_proxies")
def recover_parked_proxies() -> dict[str, int]:
    """Probe each parked proxy with a HEAD against ``example.com``; unpark on success.

    Wired into the backend Beat schedule (``recover-parked-proxies``,
    5-min cadence) and routed to the ``scrapers`` queue so it runs on the
    workers tier where the ProxyPool actually lives. Best-effort — every
    branch logs and returns a summary so an operator can spot the loop's
    progress in structlog.
    """
    import httpx  # noqa: PLC0415

    pool_obj = _get_proxy_client()._pool  # type: ignore[attr-defined]  # noqa: SLF001
    parked = pool_obj.parked_proxy_ids()
    summary = {"checked": 0, "unparked": 0, "still_failing": 0}
    for proxy_id in parked:
        url = pool_obj.get_proxy_url(proxy_id)
        if url is None:
            continue
        summary["checked"] += 1
        try:
            response = httpx.head("https://www.example.com", proxy=url, timeout=10.0)
            if 200 <= response.status_code < 400:
                pool_obj.unpark(proxy_id)
                summary["unparked"] += 1
                continue
        except httpx.RequestError as exc:
            logger.info("recover_proxy_probe_failed", proxy_id=proxy_id, error=str(exc))
        summary["still_failing"] += 1

    logger.info("recover_parked_proxies_completed", **summary)
    return summary


@shared_task(name="workers.scrapers.run_scraper_plugin", base=BaseScraperTask, bind=True)
def run_scraper_plugin(self, plugin_name: str, intent: dict[str, Any]) -> list[dict[str, Any]]:
    """Dispatch a plugin run by name.

    Returns the list of ScraperResult-shaped dicts so
    :meth:`BaseScraperTask.after_return` enqueues the ETL chain on the
    backend Celery queue. Telemetry is reported synchronously after the
    plugin call regardless of outcome — the ``BaseScraperTask`` audit
    hooks already handle the started/completed/failed events.
    """
    cls = get_plugin(plugin_name)
    if cls is None:
        logger.error("plugin_not_found", plugin=plugin_name)
        return []

    plugin = cls(http_client=_get_proxy_client())
    search_id = int(intent.get("search_id") or 0)
    if search_id > 0:
        report_search_scraper_status(
            search_id=search_id,
            source_name=plugin_name,
            task_id=str(self.request.id),
            status="RUNNING",
        )

    started = time.monotonic()
    success = False
    failure_reason: str | None = None
    try:
        results = plugin.search(intent)
        success = True
        if search_id > 0:
            report_search_scraper_status(
                search_id=search_id,
                source_name=plugin_name,
                task_id=str(self.request.id),
                status="SUCCESS",
                result_count=len(results),
            )
        return results
    except Exception as exc:  # noqa: BLE001
        failure_reason = f"{type(exc).__name__}: {exc}"[:512]
        if search_id > 0:
            report_search_scraper_status(
                search_id=search_id,
                source_name=plugin_name,
                task_id=str(self.request.id),
                status="FAILURE",
                error=failure_reason,
            )
        # Re-raising lets BaseScraperTask.on_failure / on_retry fire.
        raise
    finally:
        latency_ms = int((time.monotonic() - started) * 1000)
        report_telemetry(
            source_name=plugin_name,
            success=success,
            latency_ms=latency_ms,
            failure_reason=failure_reason,
        )
