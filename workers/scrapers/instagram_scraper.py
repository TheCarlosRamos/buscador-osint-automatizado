"""Instagram scraper — username existence check.

Migrated from ``web_crawlers_/backend/scrapers/instagram/scraper.py``.
The prototype hit ``/<username>/`` and inferred existence from the
status code; same approach here. EMAIL queries get the local-part
treated as the username.

Instagram returns a JS-only shell to many non-browser UAs (the
requests-path then either 4xx's or hands back HTML where the
``__NEXT_DATA__`` blob is absent). When the requests-path can't decide,
fall back to the Playwright path through ``http_client.render`` —
running on the headed image, with the leased proxy.
"""

from __future__ import annotations

import base64
from typing import Any

import structlog

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result

logger = structlog.get_logger(__name__)

_PROFILE_URL = "https://www.instagram.com/{username}/"
# Markers we look for in the rendered HTML to confirm the profile exists.
# ``profilePage_`` appears in IG's body class on real profile pages;
# ``"username":"<name>"`` appears in the embedded JSON blob. Either is
# enough to flip ``exists`` to True without scraping PII.
_PROFILE_MARKERS = ("profilePage_", '"username":"')
# Sentinel string IG renders for a missing handle.
_NOT_FOUND_MARKER = "Sorry, this page isn"


@scraper_plugin(
    name="instagram",
    supports=["NAME", "EMAIL"],
    requires_role="INVESTIGATOR",
    needs_browser=True,
    requires_residential_proxy=True,
)
class InstagramScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).replace(" ", "").lower()
        intent_type = intent.get("type")

        if intent_type == "EMAIL":
            if "@" not in value:
                return []
            value = value.split("@")[0]

        if not value or not all(c.isalnum() or c in "._" for c in value):
            return []

        url = _PROFILE_URL.format(username=value)
        result = self._check_via_requests(value, url)
        if result is None:
            result = self._check_via_render(value, url)
        if result is None:
            return []

        media: list[dict] = []
        try:
            r = self.http_client.get(url)
            if r.ok:
                media.append(
                    {
                        "filename": f"instagram-{value}.html",
                        "content_type": r.headers.get("content-type", "text/html").split(";")[0].strip(),
                        "content_b64": base64.b64encode(r.content).decode("ascii"),
                    }
                )
        except Exception:  # noqa: BLE001, S110
            pass
        return [make_result(intent, source=self.name, raw_payload=result, media=media)]

    def _check_via_requests(self, username: str, url: str) -> dict[str, Any] | None:
        try:
            response = self.http_client.get(url)
        except Exception:  # noqa: BLE001
            return None
        if response.status_code not in (200, 302):
            return None
        return {
            "username": username,
            "url": url,
            "exists": response.status_code == 200,
            "tipo": "perfil",
        }

    def _check_via_render(self, username: str, url: str) -> dict[str, Any] | None:
        render = getattr(self.http_client, "render", None)
        if render is None:
            return None
        try:
            html = render(url)
        except Exception as exc:  # noqa: BLE001
            logger.warning("instagram_render_failed", username=username, error=str(exc))
            return None
        if not html:
            return None
        if _NOT_FOUND_MARKER in html:
            return None
        if not any(marker in html for marker in _PROFILE_MARKERS):
            return None
        return {
            "username": username,
            "url": url,
            "exists": True,
            "tipo": "perfil",
        }
