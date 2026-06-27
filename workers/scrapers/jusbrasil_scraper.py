"""Jusbrasil scraper — court records and jurisprudence.

Migrated from ``web_crawlers_/backend/scrapers/jusbrasil/scraper.py``.
Drops the prototype's manual env-var proxy resolution + UA rotation —
``ProxyClient`` owns both now.

Supports CPF, ``requires_role="SUPERVISOR"``.
"""

from __future__ import annotations

import base64
from typing import Any

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result

_BASE_URL = "https://www.jusbrasil.com.br/busca"
_RELEVANT_PATH_HINTS = ("jusbrasil.com.br", "/busca/", "/processos/", "/jurisprudencia/")
_SELECTORS = (
    "a.resultado-busca-link",
    'a[href*="/busca/"]',
    "div.container-resultado a",
    'a[data-testid*="resultado"]',
    "a",
)


# Jusbrasil sits behind Cloudflare, which blocks/challenges datacenter ASNs, so a
# residential egress is required — direct requests return a challenge page and the
# scraper yields nothing. ``requires_residential_proxy`` gates it out of
# orchestration when no pool is configured (#384/#400) rather than dispatching it
# to fail silently. Slim (``needs_browser=False``): fetched over HTTP via the
# residential ProxyClient.
@scraper_plugin(
    name="jusbrasil",
    supports=["NAME", "CPF"],
    requires_role="INVESTIGATOR",
    requires_residential_proxy=True,
)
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

        final: list[dict] = []
        for item in results[:20]:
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
            final.append(make_result(intent, source=self.name, raw_payload=item, media=media))
        return final
