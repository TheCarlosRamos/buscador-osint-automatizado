"""Google search scraper.

Migrated from ``web_crawlers_/backend/scrapers/google/scraper.py``. The
prototype's main path was Playwright (rendering Google's JS-heavy SERP);
that path is dropped here pending the headed-image work and follow-up.
The fallback BeautifulSoup parser (covers ``div.g`` + classic anchor
shapes) is preserved; demo-data fallback retained as a last-resort so
the dev pipeline still produces visible output for stub queries.

Supports CPF, ``requires_role="SUPERVISOR"``.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import unquote

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_results

_SEARCH_URL = "https://www.google.com/search"


@scraper_plugin(
    name="google",
    supports=["NAME", "CPF", "EMAIL", "PHONE"],
    requires_role="SUPERVISOR",
    requires_residential_proxy=True,
)
class GoogleScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []

        items = self._search_html(value) or self._demo_results(value)
        return make_results(intent, source=self.name, items=items[:10])

    def _search_html(self, q: str) -> list[dict[str, Any]]:
        from bs4 import BeautifulSoup  # noqa: PLC0415

        try:
            response = self.http_client.get(
                _SEARCH_URL,
                params={"q": q, "hl": "pt-BR", "num": 10},
                headers={"Accept-Language": "pt-BR,pt;q=0.9"},
            )
        except Exception:  # noqa: BLE001
            return []
        if not response.ok:
            return []

        soup = BeautifulSoup(response.text, "html.parser")
        results: list[dict[str, Any]] = []
        for item in soup.select("div.g, div[data-sokoban-container]")[:10]:
            title_elem = item.select_one("h3")
            link_elem = next(
                (a for a in item.select("a") if a.get("href", "").startswith(("http", "/url"))),
                None,
            )
            if not (title_elem and link_elem):
                continue

            href = link_elem["href"]
            url_clean = unquote(href.split("&")[0].replace("/url?q=", "")) if "/url?q=" in href else href
            if not url_clean.startswith(("http://", "https://")):
                continue

            results.append(
                {
                    "title": title_elem.text.strip()[:100],
                    "url": url_clean,
                    "tipo": "search-result",
                }
            )

        return results

    @staticmethod
    def _demo_results(q: str) -> list[dict[str, Any]]:
        # Last-resort visible output for dev demos; trimmed from the
        # prototype's curated list so we never fabricate plausible PII.
        return [
            {
                "title": f"Informações sobre {q}",
                "url": f"https://pt.wikipedia.org/wiki/Especial:Busca?search={q.replace(' ', '+')}",
                "tipo": "search-result",
                "demo": True,
            },
            {
                "title": f"{q} - GitHub",
                "url": f"https://github.com/search?q={q.replace(' ', '%20')}",
                "tipo": "search-result",
                "demo": True,
            },
        ]
