"""Facebook scraper — public profile lookup via DuckDuckGo.

Migrated from ``web_crawlers_/backend/scrapers/facebook/scraper.py``.
Facebook blocks direct scraping aggressively; the prototype routed
discovery through DuckDuckGo's HTML interface, which surfaces public
``facebook.com`` profile links. We keep that approach.

DuckDuckGo itself sometimes returns a 202 rate-limit shell or a
JS-rendered SPA when hit from a non-browser UA. When the requests-path
returns no usable Facebook profile links, fall back to
``http_client.render`` (headed image only) to load the same DDG URL
through Chromium and parse the rendered DOM.
"""

from __future__ import annotations

import base64
from typing import Any
from urllib.parse import quote_plus, urlparse

import structlog

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result

logger = structlog.get_logger(__name__)

_DDG_URL = "https://html.duckduckgo.com/html/"


@scraper_plugin(
    name="facebook",
    supports=["NAME"],
    requires_role="INVESTIGATOR",
    needs_browser=True,
    requires_residential_proxy=True,
)
class FacebookScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []

        items = self._search_via_requests(value) or self._search_via_render(value)
        results = []
        for item in items:
            url = item.get("url", "")
            media: list[dict] = []
            if url:
                try:
                    r = self.http_client.get(url)
                    if r.ok:
                        fname = url.rstrip("/").split("/")[-1][:64] or "profile"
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

    def _search_via_requests(self, value: str) -> list[dict[str, Any]]:
        # bs4 is a heavy import — defer until we know the call is going
        # to do real work so an empty-value invocation can return [] in
        # an environment without bs4 installed (issue #233).
        from bs4 import BeautifulSoup  # noqa: PLC0415

        try:
            response = self.http_client.post(
                _DDG_URL,
                data={"q": f"site:facebook.com {value}"},
            )
        except Exception:  # noqa: BLE001
            return []
        if not response.ok:
            return []
        return self._parse_ddg(BeautifulSoup(response.text, "html.parser"))

    def _search_via_render(self, value: str) -> list[dict[str, Any]]:
        render = getattr(self.http_client, "render", None)
        if render is None:
            return []
        from bs4 import BeautifulSoup  # noqa: PLC0415

        # DDG's HTML endpoint accepts the query as a GET param too —
        # that's the form Playwright can navigate to without needing a
        # POST round-trip. quote_plus escapa `&`, `?`, `=` etc. — um simples
        # `replace(' ', '+')` não cobre esses casos e quebra a query.
        url = f"{_DDG_URL}?q=site%3Afacebook.com+{quote_plus(value)}"
        try:
            html = render(url)
        except Exception as exc:  # noqa: BLE001
            logger.warning("facebook_render_failed", error=str(exc))
            return []
        if not html:
            return []
        return self._parse_ddg(BeautifulSoup(html, "html.parser"))

    @staticmethod
    def _parse_ddg(soup: Any) -> list[dict[str, Any]]:
        seen: set[str] = set()
        results: list[dict[str, Any]] = []
        for anchor in soup.select("a.result__a, a.result__url"):
            href = anchor.get("href", "")
            text = anchor.text.strip()
            if "facebook.com" not in href:
                continue
            parsed = urlparse(href)
            # Drop trackers / login redirects; keep canonical profile URLs.
            if parsed.path in ("", "/", "/login", "/login.php"):
                continue
            if href in seen:
                continue
            seen.add(href)
            results.append(
                {
                    "title": text or parsed.path,
                    "url": href,
                    "tipo": "perfil",
                }
            )
            if len(results) >= 5:
                break
        return results
