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

import os
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from database.models import ScraperHealthHistory, Source

logger = structlog.get_logger(__name__)

MAX_PAGE_SIZE = 200

# Role hierarchy mirrors ``workers/shared/registry.py:ROLE_HIERARCHY``.
# Duplicated here (one-time copy of a stable enum, not the lossy filter
# logic the issue warned against) so the orchestration fan-out filter
# stays in pure SQL without importing from workers/.
_ROLE_RANK: dict[str, int] = {
    "INVESTIGATOR": 0,
    "SUPERVISOR": 1,
    "ADMINISTRATOR": 2,
}


def _residential_proxy_enabled() -> bool:
    """``True`` when ``RESIDENTIAL_PROXY_ENABLED=true`` (matches workers'
    registry filter; see #198)."""
    return os.environ.get("RESIDENTIAL_PROXY_ENABLED", "false").strip().lower() == "true"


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


def select_sources_for_query(
    db: Session,
    *,
    intent_type: str,
    caller_role: str,
) -> list[Source]:
    """Return active Source rows that match ``intent_type`` and the caller's role (#197).

    Used by the orchestration fan-out (``start_search``) to pick which
    plugins to dispatch ``run_scraper_plugin`` to. Source-table-driven so
    the backend never imports the workers' plugin registry — the
    metadata is mirrored onto the Source row at worker boot time via
    ``POST /api/internal/sources/{name}``.

    Filters applied (must all hold):

    - ``is_active = true``
    - ``intent_type`` is in ``supports``
    - the caller's role rank ≥ the source's ``requires_role`` rank
      (so a ``SUPERVISOR`` plugin is dropped for ``INVESTIGATOR`` callers
      — the LGPD warrant gate).
    - the source does not require a residential proxy, OR
      ``RESIDENTIAL_PROXY_ENABLED=true`` (matches the workers' filter
      so the orchestrator never dispatches a plugin the worker would
      then refuse). See #198.

    Ordered by ``priority DESC, name ASC`` for deterministic fan-out.
    Unknown ``caller_role`` values are treated as ``INVESTIGATOR`` —
    fail-closed: a misconfigured role string never grants escalated
    access.
    """
    caller_rank = _ROLE_RANK.get(caller_role.upper() if caller_role else "", 0)
    intent_normalized = (intent_type or "").upper()
    residential_ok = _residential_proxy_enabled()

    rows = list(db.execute(select(Source).where(Source.is_active.is_(True))).scalars())

    selected: list[Source] = []
    for row in rows:
        # ``supports`` is JSON; tolerate both list-of-strings and a stray
        # ``None`` from a pre-#197 row that was registered without
        # plugin metadata. SQL-level filtering would force per-dialect
        # JSON containment syntax (``?`` in PG, ``json_each`` in
        # SQLite); the bounded list of sources makes a Python filter
        # cheap and dialect-portable.
        supports = row.supports or []
        if intent_normalized not in {str(s).upper() for s in supports}:
            continue
        required_rank = _ROLE_RANK.get((row.requires_role or "INVESTIGATOR").upper(), 0)
        if caller_rank < required_rank:
            continue
        if row.requires_residential_proxy and not residential_ok:
            continue
        selected.append(row)

    selected.sort(key=lambda s: (-s.priority, s.name))
    return selected
