"""Pydantic schemas for the scraper-health HTTP layer (issue #179)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ScraperHealthItemResponse(BaseModel):
    """One source's health snapshot.

    Reads from the ``sources`` table (not ``scraper_health``) — the
    ``Source`` row carries the live telemetry maintained by
    :func:`src.source.service.update_telemetria_fonte` after each scrape
    attempt. ``ScraperHealth`` is the modelling-doc name for the same
    concept; the live data lives on ``Source`` per #90 / #105.
    """

    model_config = ConfigDict(from_attributes=True)

    name: str
    status: str = Field(
        description="One of UNKNOWN / ACTIVE / DEGRADED / BROKEN.",
    )
    success_rate: float | None = Field(
        default=None,
        description="0.0–1.0 (Numeric(5,4) on the DB side). Null until the first scrape.",
    )
    avg_latency_ms: int | None = Field(
        default=None,
        description="Running mean of scrape latencies. Null until the first scrape.",
    )
    last_check_at: datetime | None = None
    last_failure_reason: str | None = Field(
        default=None,
        description=(
            "Human-readable last-failure cause (issue #188). Written on scrape failure, cleared on the next success."
        ),
    )
    total_attempts: int = Field(
        default=0,
        description=(
            "Total scrape attempts recorded. Used by the frontend to show progress toward the UNKNOWN→ACTIVE threshold."
        ),
    )


class ScraperHealthListResponse(BaseModel):
    """Envelope for ``GET /api/scrapers/health``.

    Not paginated — the source registry is small (handful of entries),
    and the dashboard renders all rows. If the registry grows past a
    few dozen entries this will need to flip to a paginated envelope.
    """

    items: list[ScraperHealthItemResponse]


class ScraperHealthHistoryItemResponse(BaseModel):
    """One historical telemetry sample for a single source (issue #189).

    Mirrors the snapshot fields ``Source`` carries today, plus a
    ``sampled_at`` timestamp the Beat job stamps when it copied the row.
    Distinct schema from the snapshot because the field is ``sampled_at``
    here vs. ``last_check_at`` on the live row — the former is when *we*
    sampled, the latter is when the scraper *itself* last ran.
    """

    model_config = ConfigDict(from_attributes=True)

    sampled_at: datetime
    status: str = Field(description="One of UNKNOWN / ACTIVE / DEGRADED / BROKEN.")
    success_rate: float | None = None
    avg_latency_ms: int | None = None
    last_failure_reason: str | None = None


class ScraperHealthHistoryListResponse(BaseModel):
    """Paginated envelope for ``GET /api/scrapers/health?history=true&source=...`` (#189).

    Mirrors the pagination convention used by ``GET /api/audit-logs`` and
    ``GET /api/auth/admin/users``: ``items`` + ``total`` + ``page`` +
    ``page_size``. ``source`` is echoed back so the client doesn't need to
    track which request a stale response belonged to (the modal can switch
    sources before the previous fetch returns).
    """

    items: list[ScraperHealthHistoryItemResponse]
    total: int
    page: int
    page_size: int
    source: str
