"""Facebook scraper — public profile lookup via DuckDuckGo.

Migrated from ``web_crawlers_/backend/scrapers/facebook/scraper.py``.
Facebook blocks direct scraping aggressively; the prototype routed
discovery through DuckDuckGo's HTML interface, which surfaces public
``facebook.com`` profile links. We keep that approach.

Playwright enrichment dropped here — follow-up issue.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_results

_DDG_URL = "https://html.duckduckgo.com/html/"


@scraper_plugin(
    name="facebook",
    supports=["NAME"],
    requires_role="INVESTIGATOR",
    requires_residential_proxy=True,
)
class FacebookScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []
        # bs4 is a heavy import — defer until we know the call is going
        # to do real work so an empty-value invocation can return [] in
        # an environment without bs4 installed (issue #233).
        from bs4 import BeautifulSoup  # noqa: PLC0415

        try:
            response = self.http_client.post(
                _DDG_URL,
                data={"q": f"site:facebook.com {value}"},
            )
        except Exception:  # noqa: BLE001
            return []
        if not response.ok:
            return []

        soup = BeautifulSoup(response.text, "html.parser")
        seen: set[str] = set()
        results: list[dict[str, Any]] = []
        for anchor in soup.select("a.result__a, a.result__url"):
            href = anchor.get("href", "")
            text = anchor.text.strip()
            if "facebook.com" not in href:
                continue
            parsed = urlparse(href)
            # Drop trackers / login redirects; keep canonical profile URLs.
            if parsed.path in ("", "/", "/login", "/login.php"):
                continue
            if href in seen:
                continue
            seen.add(href)
            results.append(
                {
                    "title": text or parsed.path,
                    "url": href,
                    "tipo": "perfil",
                }
            )
            if len(results) >= 5:
                break

        return make_results(intent, source=self.name, items=results)
