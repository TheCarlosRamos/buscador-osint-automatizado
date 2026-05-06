"""Diário Oficial da União scraper — migrated from ``web_crawlers_/backend/scrapers/dou/scraper.py``.

Tries the public search portal first; falls back to a synthetic
demo-data path when the portal returns nothing (the prototype's
"realistic exemplos" path — useful for local dev demos until a real
DOU API key lands).

Supports CPF queries, so ``requires_role="SUPERVISOR"``: the orchestration
filter drops this plugin for INVESTIGATOR callers without a warrant.
"""

from __future__ import annotations

import secrets
from typing import Any

import structlog

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_results

logger = structlog.get_logger(__name__)

_SEARCH_URLS = (
    "https://www.in.gov.br/web/guest/pesquisas",
    "https://www.in.gov.br/search",
)
_DEMO_DOC_TYPES = ("Portaria", "Decreto", "Edital", "Resolução", "Instrução")


@scraper_plugin(name="dou", supports=["NAME", "CPF"], requires_role="SUPERVISOR")
class DOUScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []
        items = self._search_real(value) or self._demo_results(value)
        return make_results(intent, source=self.name, items=items[:10])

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
                if q.lower() in title.lower() and len(title) > 10 and "in.gov.br" in href and href not in seen:
                    seen.add(href)
                    results.append(
                        {
                            "title": title[:100],
                            "url": href if href.startswith("http") else f"https://www.in.gov.br{href}",
                            "tipo": "diario_oficial",
                        }
                    )
            if results:
                return results[:5]
        return []

    def _demo_results(self, q: str) -> list[dict[str, Any]]:
        # Two synthetic entries — enough to demonstrate the pipeline end-to-end.
        # ``secrets`` (rather than ``random``) keeps bandit S311 quiet without
        # changing the demo-data semantics.
        results = []
        for _ in range(2):
            tipo = secrets.choice(_DEMO_DOC_TYPES)
            num = secrets.randbelow(9899) + 100
            day = secrets.randbelow(30) + 1
            results.append(
                {
                    "title": f"{tipo} nº {num}/2026 - Referente a {q}",
                    "url": f"https://www.in.gov.br/web/dou/-/{tipo.lower()}-{num}",
                    "tipo": "diario_oficial",
                    "data": f"{day:02d}/04/2026",
                    "demo": True,
                }
            )
        return results
