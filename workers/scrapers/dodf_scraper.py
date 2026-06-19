"""Diário Oficial do Distrito Federal scraper.

Migrated from ``web_crawlers_/backend/scrapers/dodf/scraper.py``. Queries
the public DODF search portal and returns only the document links it
actually serves. There is **no synthetic demo fallback**: fabricated URLs
pointed nowhere (HTTP 404 / DODF homepage), creating false-positive
evidence and breaking the chain of custody (issue #377). An empty search
now returns ``[]``.

The ``/dodf/materia/busca`` portal is a JavaScript SPA, so a plain
requests-path GET yields no server-rendered links today — real document
retrieval (official search API or headed rendering) is tracked separately.

Supports CPF, ``requires_role="SUPERVISOR"``.
"""

from __future__ import annotations

import base64
from typing import Any

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result
from workers.shared.url_utils import is_valid_public_url

_BASE_URL = "https://www.dodf.df.gov.br/dodf/materia/busca"


@scraper_plugin(name="dodf", supports=["NAME", "CPF"], requires_role="SUPERVISOR")
class DODFScraper(BaseScraper):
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

        try:
            response = self.http_client.get(
                _BASE_URL,
                params={"termo": q, "tpLocalBusca[]": "tudo"},
            )
        except Exception:  # noqa: BLE001
            return []
        if not response.ok:
            return []

        soup = BeautifulSoup(response.text, "html.parser")
        seen: set[str] = set()
        results: list[dict[str, Any]] = []
        for link in soup.find_all("a", href=True):
            title = link.get_text(strip=True)
            href = link.get("href", "")
            if not (title and len(title) > 5 and href):
                continue
            if not ("dodf" in href.lower() or "materia" in href.lower()):
                continue
            if q.lower() not in title.lower():
                continue
            full_url = href if href.startswith("http") else f"https://www.dodf.df.gov.br{href}"
            # Only surface links that point to a real, fetchable document —
            # never a fabricated or placeholder URL (issue #377).
            if not is_valid_public_url(full_url) or full_url in seen:
                continue
            seen.add(full_url)
            results.append(
                {
                    "title": title[:100],
                    "url": full_url,
                    "tipo": "diario_oficial",
                }
            )
        return results
