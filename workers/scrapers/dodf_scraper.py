"""Diário Oficial do Distrito Federal scraper.

Migrated from ``web_crawlers_/backend/scrapers/dodf/scraper.py``. Same
shape as ``dou_scraper`` — real query first, fall back to synthetic demo
data so the dev pipeline produces something visible without a live
DODF API key.

Supports CPF, ``requires_role="SUPERVISOR"``.
"""

from __future__ import annotations

import secrets
from typing import Any

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_results

_BASE_URL = "https://www.dodf.df.gov.br/dodf/materia/busca"
_DEMO_DOC_TYPES = ("Portaria", "Decreto", "Aviso", "Edital", "Circular")


@scraper_plugin(name="dodf", supports=["NAME", "CPF"], requires_role="SUPERVISOR")
class DODFScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []
        items = self._search_real(value) or self._demo_results(value)
        return make_results(intent, source=self.name, items=items[:10])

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
