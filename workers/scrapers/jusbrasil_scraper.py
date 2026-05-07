"""Jusbrasil scraper — court records and jurisprudence.

Migrated from ``web_crawlers_/backend/scrapers/jusbrasil/scraper.py``.
Drops the prototype's manual env-var proxy resolution + UA rotation —
``ProxyClient`` owns both now.

Supports CPF, ``requires_role="SUPERVISOR"``.
"""

from __future__ import annotations

from typing import Any

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_results

_BASE_URL = "https://www.jusbrasil.com.br/busca"
_RELEVANT_PATH_HINTS = ("jusbrasil.com.br", "/busca/", "/processos/", "/jurisprudencia/")
_SELECTORS = (
    "a.resultado-busca-link",
    'a[href*="/busca/"]',
    "div.container-resultado a",
    'a[data-testid*="resultado"]',
    "a",
)


@scraper_plugin(name="jusbrasil", supports=["NAME", "CPF"], requires_role="SUPERVISOR")
class JusbrasilScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []
        # bs4 is a heavy import — defer until we know the call is going
        # to do real work so an empty-value invocation can return [] in
        # an environment without bs4 installed (issue #233).
        from bs4 import BeautifulSoup  # noqa: PLC0415

        try:
            response = self.http_client.get(
                _BASE_URL,
                params={"q": value},
                headers={"Accept-Language": "pt-BR,pt;q=0.9"},
            )
        except Exception:  # noqa: BLE001
            return []
        if not response.ok:
            return []

        soup = BeautifulSoup(response.text, "html.parser")
        results: list[dict[str, Any]] = []
        seen: set[str] = set()

        for selector in _SELECTORS:
            for anchor in soup.select(selector)[:10]:
                text = (anchor.text or "").strip()
                href = anchor.get("href", "")
                if not (text and href and len(text) > 5):
                    continue
                if not any(hint in href for hint in _RELEVANT_PATH_HINTS):
                    continue
                url = href if href.startswith("http") else f"https://www.jusbrasil.com.br{href}"
                if url in seen:
                    continue
                seen.add(url)
                results.append(
                    {
                        "title": text[:100],
                        "url": url,
                        "tipo": "jurisprudencia" if "/jurisprudencia/" in href else "processo",
                    }
                )
            if len(results) >= 3:
                break

        return make_results(intent, source=self.name, items=results[:20])
