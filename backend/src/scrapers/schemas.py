"""Pydantic schemas for the scraper-health HTTP layer (issue #179)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ScraperHealthItemResponse(BaseModel):
    """One source's health snapshot.

    Reads from the ``sources`` table (not ``scraper_health``) — the
    ``Source`` row carries the live telemetry maintained by
    :func:`src.fonte.service.update_telemetria_fonte` after each scrape
    attempt. ``ScraperHealth`` is the modelling-doc name for the same
    concept; the live data lives on ``Source`` per #90 / #105.

    ``last_failure_reason`` is currently always ``None`` — see the
    follow-up issue filed alongside this PR for the column + writer.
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
            "Human-readable last-failure cause. Currently always null — a "
            "follow-up issue adds the column + writer to ``Source``."
        ),
    )


class ScraperHealthListResponse(BaseModel):
    """Envelope for ``GET /api/scrapers/health``.

    Not paginated — the source registry is small (handful of entries),
    and the dashboard renders all rows. If the registry grows past a
    few dozen entries this will need to flip to a paginated envelope.
    """

    items: list[ScraperHealthItemResponse]
