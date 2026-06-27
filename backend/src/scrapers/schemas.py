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
    proxy_required: bool = Field(
        default=False,
        description=(
            "Whether this source needs a residential egress proxy (``Source.requires_residential_proxy``). "
            "When true and the envelope's ``proxy_pool_configured`` is false, the source silently returns "
            "no results in production — the dashboard renders a 'Sem proxy' warning chip (#400)."
        ),
    )


class ScraperHealthListResponse(BaseModel):
    """Envelope for ``GET /api/scrapers/health``.

    Not paginated — the source registry is small (handful of entries),
    and the dashboard renders all rows. If the registry grows past a
    few dozen entries this will need to flip to a paginated envelope.

    The two anonymity flags (#337) let the dashboard warn the operator when
    scrapers may be issuing **direct** (un-proxied) requests, which would leak
    the institutional egress IP. The panel otherwise shows a source as
    "ACTIVE" without distinguishing active-with-proxy from active-without.
    """

    items: list[ScraperHealthItemResponse]
    anonymity_required: bool = Field(
        default=False,
        description=(
            "Whether ``ANONYMITY_REQUIRED`` is set — when true the workers "
            "fail closed (refuse direct requests) if no proxy is leasable."
        ),
    )
    proxy_pool_configured: bool = Field(
        default=False,
        description=(
            "Whether an egress proxy pool is configured (``PROXY_POOL_URLS``). "
            "When false and ``anonymity_required`` is also false, scrapers fall "
            "back to direct requests and the egress IP is the host's (#198)."
        ),
    )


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
