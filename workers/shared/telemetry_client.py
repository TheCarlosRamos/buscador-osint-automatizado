"""Thin client for backend's internal telemetry endpoint (issues #23, #24).

Workers cannot reach Postgres directly (``scraper-net`` is internal). They
report per-scrape outcomes to ``POST /api/internal/sources/{name}/telemetry``
which calls the existing :func:`src.source.service.update_telemetria_fonte`
on the backend side. Every call is best-effort — a backend outage must
never crash a worker.

The boot-time ``ensure_source_registered`` POST is idempotent and runs
once per plugin so a fresh deploy materialises ``Source`` rows without
an Alembic seed.
"""

from __future__ import annotations

import os
from typing import Any

import httpx
import structlog

logger = structlog.get_logger(__name__)

_DEFAULT_TIMEOUT_S = 5.0


def _backend_url() -> str:
    """Resolve the internal backend URL — defaults to the docker-compose name."""
    return os.environ.get("BACKEND_INTERNAL_URL", "http://backend:8000").rstrip("/")


def _worker_api_key() -> str:
    """Resolve the worker→backend shared secret. Empty disables auth (dev)."""
    return os.environ.get("WORKER_API_KEY", "")


def report_telemetry(
    *,
    source_name: str,
    success: bool,
    latency_ms: int,
    failure_reason: str | None = None,
    timeout: float = _DEFAULT_TIMEOUT_S,
) -> bool:
    """POST one telemetry sample. Returns ``True`` on 2xx, ``False`` otherwise."""
    url = f"{_backend_url()}/api/internal/sources/{source_name}/telemetry"
    headers = {"X-Worker-Key": _worker_api_key()}
    payload: dict[str, Any] = {
        "success": success,
        "latency_ms": max(0, int(latency_ms)),
        "failure_reason": failure_reason,
    }
    try:
        response = httpx.post(url, json=payload, headers=headers, timeout=timeout)
        if 200 <= response.status_code < 300:
            return True
        logger.warning(
            "telemetry_post_non_2xx",
            source=source_name,
            status=response.status_code,
            body=response.text[:200],
        )
        return False
    except httpx.RequestError as exc:
        logger.warning("telemetry_post_failed", source=source_name, error=str(exc))
        return False


def report_search_scraper_status(
    *,
    search_id: int,
    source_name: str,
    task_id: str,
    status: str,
    result_count: int = 0,
    error: str | None = None,
    timeout: float = _DEFAULT_TIMEOUT_S,
) -> bool:
    """POST one per-search scraper lifecycle update to the backend."""
    url = f"{_backend_url()}/api/internal/searches/{search_id}/scrapers/{source_name}/status"
    headers = {"X-Worker-Key": _worker_api_key()}
    payload: dict[str, Any] = {
        "task_id": task_id,
        "status": status,
        "result_count": max(0, int(result_count)),
        "error": error,
    }
    try:
        response = httpx.post(url, json=payload, headers=headers, timeout=timeout)
        if 200 <= response.status_code < 300:
            return True
        logger.warning(
            "search_scraper_status_non_2xx",
            source=source_name,
            search_id=search_id,
            status=response.status_code,
            body=response.text[:200],
        )
        return False
    except httpx.RequestError as exc:
        logger.warning("search_scraper_status_failed", source=source_name, search_id=search_id, error=str(exc))
        return False


def ensure_source_registered(
    *,
    source_name: str,
    type_: str = "engine",
    priority: int = 0,
    supports: list[str] | None = None,
    requires_role: str = "INVESTIGATOR",
    needs_browser: bool = False,
    requires_residential_proxy: bool = False,
    timeout: float = _DEFAULT_TIMEOUT_S,
) -> bool:
    """Idempotent boot-time POST. Returns ``True`` on 2xx (created or exists).

    Plugin-registry metadata fields (``supports``, ``requires_role``,
    ``needs_browser``, ``requires_residential_proxy``) are #197's
    addition — they let the orchestration fan-out filter Source rows
    in pure SQL without backend importing the workers' registry.
    """
    url = f"{_backend_url()}/api/internal/sources/{source_name}"
    headers = {"X-Worker-Key": _worker_api_key()}
    payload: dict[str, Any] = {
        "type": type_,
        "priority": priority,
        "supports": list(supports or []),
        "requires_role": requires_role,
        "needs_browser": needs_browser,
        "requires_residential_proxy": requires_residential_proxy,
    }
    try:
        response = httpx.post(url, json=payload, headers=headers, timeout=timeout)
        if 200 <= response.status_code < 300:
            logger.info(
                "source_registered",
                source=source_name,
                status_code=response.status_code,
            )
            return True
        logger.warning(
            "source_registration_non_2xx",
            source=source_name,
            status=response.status_code,
            body=response.text[:200],
        )
        return False
    except httpx.RequestError as exc:
        logger.warning("source_registration_failed", source=source_name, error=str(exc))
        return False
