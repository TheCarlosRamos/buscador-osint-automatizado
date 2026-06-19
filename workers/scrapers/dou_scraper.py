"""Diário Oficial da União scraper — migrated from ``web_crawlers_/backend/scrapers/dou/scraper.py``.

Queries the public ``in.gov.br`` search portal and returns only the
publication links it actually serves. There is **no synthetic demo
fallback**: fabricated URLs pointed nowhere, creating false-positive
evidence and breaking the chain of custody (issue #377). An empty search
now returns ``[]``.

The ``in.gov.br`` search is a JavaScript SPA, so a plain requests-path GET
yields no server-rendered links today — real publication retrieval
(official DOU/INLABS API or headed rendering) is tracked separately.

Supports CPF queries, so ``requires_role="SUPERVISOR"``: the orchestration
filter drops this plugin for INVESTIGATOR callers without a warrant.
"""

from __future__ import annotations

import base64
from typing import Any

import structlog

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result
from workers.shared.url_utils import is_valid_public_url

logger = structlog.get_logger(__name__)

_SEARCH_URLS = (
    "https://www.in.gov.br/web/guest/pesquisas",
    "https://www.in.gov.br/search",
)


@scraper_plugin(name="dou", supports=["NAME", "CPF"], requires_role="SUPERVISOR")
class DOUScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []
        results = []
        for item in self._search_real(value)[:10]:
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

    def _search_real(self, q: str) -> list[dict[str, Any]]:
        from bs4 import BeautifulSoup  # noqa: PLC0415

        for base_url in _SEARCH_URLS:
            try:
                response = self.http_client.get(base_url, params={"searchQuery": q})
            except Exception as exc:  # noqa: BLE001
                logger.warning("dou_search_request_failed", url=base_url, error=str(exc))
                continue
            if not response.ok:
                continue
            soup = BeautifulSoup(response.text, "html.parser")
            seen: set[str] = set()
            results: list[dict[str, Any]] = []
            for elem in soup.find_all("a", href=True):
                title = elem.get_text(strip=True)
                href = elem.get("href", "")
                if not (q.lower() in title.lower() and len(title) > 10 and "in.gov.br" in href and href not in seen):
                    continue
                full_url = href if href.startswith("http") else f"https://www.in.gov.br{href}"
                # Drop anything that isn't a real, fetchable document (issue #377).
                if not is_valid_public_url(full_url):
                    continue
                seen.add(href)
                results.append(
                    {
                        "title": title[:100],
                        "url": full_url,
                        "tipo": "diario_oficial",
                    }
                )
            if results:
                return results[:5]
        return []
