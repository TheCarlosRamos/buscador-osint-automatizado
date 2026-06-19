"""Adapter for the scraper result shape — issue #23.

Migrated scrapers from ``web_crawlers_/`` returned ad-hoc dicts like
``{"title": ..., "url": ..., "source": ...}``. The backend ETL chain
consumes ``backend/src/etl/schemas.py:ScraperResult``-shaped dicts:

::

    {
        "search_id": int | None,
        "inquiry_id": int | None,
        "source": str,
        "source_url": str,
        "scraped_at": iso-8601 str,
        "raw_payload": dict,
        "media": list[dict],
    }

:func:`make_result` wraps a prototype-style dict into that shape so the
porting work stays mechanical: each scraper builds its raw payload just
like it always did, and the adapter handles the structural translation.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import structlog

from workers.shared.url_utils import is_valid_public_url

logger = structlog.get_logger(__name__)


def make_result(
    intent: dict[str, Any],
    *,
    source: str,
    raw_payload: dict[str, Any],
    source_url: str | None = None,
    media: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Wrap a single result into the ScraperResult shape.

    ``source_url`` defaults to ``raw_payload.get("url", "")`` to match the
    prototype's convention; pass it explicitly when the canonical URL
    isn't the one the scraper used to fetch the page (e.g. paginated
    search results).

    As a defence-in-depth safety net (issue #377), a non-empty ``source_url``
    that fails :func:`is_valid_public_url` is logged loudly so a fabricated or
    placeholder link can never reach a dossier unnoticed. The result is still
    returned — the gate is the scraper's job; this only surfaces regressions.
    """
    url = source_url if source_url is not None else raw_payload.get("url", "")
    if url and not is_valid_public_url(url):
        logger.warning("scraper_result_non_public_url", source=source, url=url)
    return {
        "search_id": intent.get("search_id"),
        "inquiry_id": intent.get("inquiry_id"),
        "source": source,
        "source_url": url,
        "scraped_at": datetime.now(UTC).isoformat(),
        "raw_payload": raw_payload,
        "media": media or [],
    }


def make_results(
    intent: dict[str, Any],
    *,
    source: str,
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Vectorised wrapper for a list of prototype-style results."""
    return [make_result(intent, source=source, raw_payload=item) for item in items]
