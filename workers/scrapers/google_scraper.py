"""Google search scraper.

Migrated from ``web_crawlers_/backend/scrapers/google/scraper.py``. Two
extraction paths share a single BeautifulSoup parser:

1. ``http_client.get`` against the SERP — fast, but Google often serves a
   JS-only consent shell or stripped HTML to non-browser UAs.
2. Playwright fallback via ``http_client.render`` (headed image only) —
   loads the SERP through Chromium so the JS-rendered DOM is what we
   parse. Used when the requests-path returns no parseable hits or
   raises an exception.

The demo-data path is preserved as a final last-resort so dev pipelines
without the residential proxy + headed image still produce visible
output for stub queries.

Supports CPF, ``requires_role="SUPERVISOR"``, ``needs_browser=True``.
"""

from __future__ import annotations

import base64
from typing import Any
from urllib.parse import quote_plus, unquote

import structlog

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result

logger = structlog.get_logger(__name__)

_SEARCH_URL = "https://www.google.com/search"
# When the requests-path SERP is shorter than this, Google has served a
# JS-only consent shell (or an outright block). The prototype used the
# same heuristic before falling back to Playwright.
_RENDERED_HTML_MIN_BYTES = 10_000


@scraper_plugin(
    name="google",
    supports=["NAME", "CPF", "EMAIL", "PHONE"],
    requires_role="SUPERVISOR",
    needs_browser=True,
    requires_residential_proxy=True,
)
class GoogleScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []

        items = self._search_html(value) or self._search_rendered(value) or self._demo_results(value)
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

    def _search_html(self, q: str) -> list[dict[str, Any]]:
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
        return self._parse_serp(response.text)

    def _search_rendered(self, q: str) -> list[dict[str, Any]]:
        """Re-fetch the SERP through Playwright and parse the rendered DOM.

        Only callable on the headed image — ``ProxyClient.render`` raises
        ``RuntimeError`` when Playwright isn't installed, which we treat
        as "no results" so the demo fallback still kicks in for slim-image
        dev runs that accidentally hit this path.
        """
        render = getattr(self.http_client, "render", None)
        if render is None:
            return []
        # quote_plus para escapar `&`, `?`, `=`, espaços etc. — sem isso, um
        # termo como "Maria & Silva" quebra a query string. No path do
        # requests acima isso é resolvido pelo `params=` automaticamente.
        url = f"{_SEARCH_URL}?q={quote_plus(q)}&hl=pt-BR&num=10"
        try:
            html = render(url)
        except Exception as exc:  # noqa: BLE001
            logger.warning("google_render_failed", error=str(exc))
            return []
        if not html or len(html) < _RENDERED_HTML_MIN_BYTES:
            return []
        return self._parse_serp(html)

    @staticmethod
    def _parse_serp(html: str) -> list[dict[str, Any]]:
        from bs4 import BeautifulSoup  # noqa: PLC0415

        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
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
            if url_clean in seen:
                continue
            seen.add(url_clean)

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
