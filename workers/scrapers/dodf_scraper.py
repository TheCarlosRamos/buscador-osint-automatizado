"""Diário Oficial do Distrito Federal scraper.

Migrated from ``web_crawlers_/backend/scrapers/dodf/scraper.py``. Same
shape as ``dou_scraper`` — real query first, fall back to synthetic demo
data so the dev pipeline produces something visible without a live
DODF API key.

Supports CPF, ``requires_role="SUPERVISOR"``.
"""

from __future__ import annotations

import base64
import secrets
from typing import Any

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result

_BASE_URL = "https://www.dodf.df.gov.br/dodf/materia/busca"
_DEMO_DOC_TYPES = ("Portaria", "Decreto", "Aviso", "Edital", "Circular")


@scraper_plugin(name="dodf", supports=["NAME", "CPF"], requires_role="SUPERVISOR")
class DODFScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []
        items = self._search_real(value) or self._demo_results(value)
        results = []
        for item in items[:10]:
            media: list[dict] = []
            if item.get("demo"):
                html = f"<html><body><h1>{item.get('title', '')}</h1></body></html>".encode()
                media.append(
                    {
                        "filename": "demo.html",
                        "content_type": "text/html",
                        "content_b64": base64.b64encode(html).decode("ascii"),
                    }
                )
            else:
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
            if full_url in seen:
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

    def _demo_results(self, q: str) -> list[dict[str, Any]]:
        results = []
        for _ in range(2):
            tipo = secrets.choice(_DEMO_DOC_TYPES)
            num = secrets.randbelow(9899) + 100
            day = secrets.randbelow(30) + 1
            results.append(
                {
                    "title": f"{tipo} nº {num}/2026 - {q}",
                    "url": f"https://www.dodf.df.gov.br/dodf/{tipo.lower()}-{num}-2026",
                    "tipo": "diario_oficial",
                    "data": f"{day:02d}/04/2026",
                    "demo": True,
                }
            )
        return results
