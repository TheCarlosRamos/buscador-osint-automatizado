"""Scraper-health read API (issue #179).

Exposes a single endpoint, ``GET /api/scrapers/health``, that surfaces
the live ``Source`` telemetry maintained by
:func:`src.source.service.update_telemetria_fonte`. Read-only: there is
no mutation surface here — telemetry writes belong to the scrape worker
path, not the dashboard.
"""

from src.scrapers.service import list_scraper_health

__all__ = ["list_scraper_health"]
