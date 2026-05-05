"""Scraper-health read service (issue #179, extended in #188).

The dashboard reads from :class:`database.models.Source`, not from
``ScraperHealth``. The ``Source`` row carries the live per-source
telemetry maintained by :func:`src.fonte.service.update_telemetria_fonte`
after every scrape attempt; ``ScraperHealth`` is an unused stub that
predates that telemetry path.

``last_failure_reason`` was added by migration 0023 (issue #188) and is
populated by the writer in :mod:`src.fonte.service` — surfaced here
verbatim, cleared on the next successful scrape.
"""

from __future__ import annotations

from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from database.models import ScraperHealthHistory, Source

logger = structlog.get_logger(__name__)

MAX_PAGE_SIZE = 200


class SourceNotFoundError(LookupError):
    """Raised by :func:`list_scraper_health_history` when ``source_name`` doesn't match a row."""


def list_scraper_health(db: Session) -> list[dict[str, Any]]:
    """Snapshot every registered source's health, ordered by name.

    The frontend renders one card per item. Returning a plain list (no
    pagination envelope) matches the small bounded size of the source
    registry — see the schema docstring for the migration recipe if it
    grows.
    """
    rows = list(db.execute(select(Source).order_by(Source.name.asc())).scalars())
    return [
        {
            "name": row.name,
            "status": row.health_status,
            # ``Source.success_rate`` is a Numeric(5,4); cast to float
            # for JSON serialisation. ``None`` stays ``None``.
            "success_rate": float(row.success_rate) if row.success_rate is not None else None,
            "avg_latency_ms": row.avg_latency_ms,
            "last_check_at": row.last_check_at,
            "last_failure_reason": row.last_failure_reason,
        }
        for row in rows
    ]


def list_scraper_health_history(
    db: Session,
    *,
    source_name: str,
    page: int,
    page_size: int,
) -> tuple[list[dict[str, Any]], int]:
    """Paginated history for one source, latest-first (#189).

    Resolves ``source_name`` to a ``Source.id`` then reads from
    ``scraper_health_history``. Raises :class:`SourceNotFoundError` for an
    unknown source so the router can translate to a 404 — keeping the HTTP
    concern out of the service mirrors what ``src.auth.repository`` does.

    Pagination guard mirrors ``repo.list_users``: ``page >= 1`` and
    ``1 <= page_size <= MAX_PAGE_SIZE``. A bad pair raises ``ValueError``
    so router-level ``Query(ge=1, le=200)`` validation stays the only
    surface a caller normally hits.
    """
    if page < 1 or page_size < 1 or page_size > MAX_PAGE_SIZE:
        raise ValueError(f"invalid_pagination:page={page}, page_size={page_size}")

    source_id = db.execute(select(Source.id).where(Source.name == source_name)).scalar_one_or_none()
    if source_id is None:
        raise SourceNotFoundError(source_name)

    count_stmt = select(func.count(ScraperHealthHistory.id)).where(ScraperHealthHistory.source_id == source_id)
    total = int(db.execute(count_stmt).scalar_one())

    page_stmt = (
        select(ScraperHealthHistory)
        .where(ScraperHealthHistory.source_id == source_id)
        .order_by(ScraperHealthHistory.sampled_at.desc(), ScraperHealthHistory.id.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )
    rows = list(db.execute(page_stmt).scalars())

    items = [
        {
            "sampled_at": row.sampled_at,
            "status": row.health_status,
            "success_rate": float(row.success_rate) if row.success_rate is not None else None,
            "avg_latency_ms": row.avg_latency_ms,
            "last_failure_reason": row.last_failure_reason,
        }
        for row in rows
    ]
    return items, total
