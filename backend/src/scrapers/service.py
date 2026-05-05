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
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Source

logger = structlog.get_logger(__name__)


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
