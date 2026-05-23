"""Wikipedia (pt) scraper — migrated from ``web_crawlers_/backend/scrapers/wikipedia/scraper.py``.

Uses the public MediaWiki API (no auth, no aggressive rate limit) so the
``ProxyClient`` rotation is a defence-in-depth rather than a strict
requirement. Falls back to scraping the HTML search page on API failure.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result

API_URL = "https://pt.wikipedia.org/w/api.php"
WIKI_URL = "https://pt.wikipedia.org/wiki"


@scraper_plugin(name="wikipedia", supports=["NAME"], requires_role="INVESTIGATOR")
class WikipediaScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []

        items = self._search_api(value) or self._search_direct(value)
        results = []
        for item in items[:10]:
            media: list[dict] = []
            url = item.get("url", "")
            if url:
                try:
                    r = self.http_client.get(url)
                    if r.ok:
                        fname = url.rstrip("/").split("/")[-1][:64] or "page"
                        if "." not in fname:
                            fname += ".html"
                        media.append(
                            {
                                "filename": fname,
                                "content_type": r.headers.get("content-type", "text/html").split(";")[0].strip(),
                                "content_b64": base64.b64encode(r.content).decode("ascii"),
                            }
                        )
                except Exception:  # noqa: BLE001, S110
                    pass
            results.append(make_result(intent, source=self.name, raw_payload=item, media=media))
        return results

    def _search_api(self, q: str) -> list[dict[str, Any]]:
        params = {
            "action": "query",
            "list": "search",
            "srsearch": q,
            "srlimit": 10,
            "srinfo": "totalhits",
            "format": "json",
        }
        try:
            response = self.http_client.get(API_URL, params=params)
        except Exception:  # noqa: BLE001
            return []
        if not response.ok:
            return []
        try:
            data = json.loads(response.text)
        except json.JSONDecodeError:
            return []
        results = []
        for item in data.get("query", {}).get("search", []):
            title = item.get("title", "")
            snippet_clean = re.sub("<[^<]+?>", "", item.get("snippet", ""))
            results.append(
                {
                    "title": title,
                    "url": f"{WIKI_URL}/{title.replace(' ', '_')}",
                    "snippet": snippet_clean,
                    "pageid": item.get("pageid"),
                    "tipo": "enciclopedia",
                }
            )
        return results

    def _search_direct(self, q: str) -> list[dict[str, Any]]:
        from bs4 import BeautifulSoup  # noqa: PLC0415

        try:
            response = self.http_client.get(
                f"{WIKI_URL}/Especial:Busca",
                params={"search": q, "go": "Ir"},
            )
        except Exception:  # noqa: BLE001
            return []
        if not response.ok:
            return []

        soup = BeautifulSoup(response.text, "html.parser")
        results: list[dict[str, Any]] = []
        for li in soup.select("li.mw-search-result"):
            title_elem = li.select_one("a.mw-search-result-title")
            snippet_elem = li.select_one("div.mw-search-result-data")
            if not title_elem:
                continue
            href = title_elem.get("href", "")
            results.append(
                {
                    "title": title_elem.text.strip(),
                    "url": f"https://pt.wikipedia.org{href}" if href.startswith("/") else href,
                    "snippet": snippet_elem.text.strip() if snippet_elem else "",
                    "tipo": "enciclopedia",
                }
            )
        return results[:10]
