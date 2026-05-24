"""TikTok scraper — public profile lookup.

Migrated from ``web_crawlers_/backend/scrapers/tiktok/scraper.py``. The
requests-path fetches ``https://www.tiktok.com/@<username>`` and checks
for the canonical username string in the body. TikTok serves a 200 even
for non-existent handles, and frequently returns a JS-only shell to
non-browser UAs — when that happens we fall back to ``http_client.render``
(headed image only) which runs the same fetch through Chromium.
"""

from __future__ import annotations

import base64
import re
import unicodedata
from typing import Any

import structlog

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result

logger = structlog.get_logger(__name__)

_PROFILE_URL = "https://www.tiktok.com/@{username}"


def _slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9._]", "", text.lower())


def _username_candidates(name: str) -> list[str]:
    parts = name.strip().split()
    if not parts:
        return []
    base = _slugify(name.replace(" ", ""))
    candidates = [base]
    if len(parts) >= 2:
        first = _slugify(parts[0])
        last = _slugify(parts[-1])
        candidates.extend(
            [f"{first}.{last}", f"{first}{last}", f"{first}_{last}", first, last],
        )
    seen: set[str] = set()
    unique: list[str] = []
    for candidate in candidates:
        if candidate and candidate not in seen:
            seen.add(candidate)
            unique.append(candidate)
    return unique[:3]


@scraper_plugin(
    name="tiktok",
    supports=["NAME"],
    requires_role="INVESTIGATOR",
    needs_browser=True,
    requires_residential_proxy=True,
)
class TikTokScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []

        results = []
        for username in _username_candidates(value):
            url = _PROFILE_URL.format(username=username)
            if self._exists_via_requests(username, url) or self._exists_via_render(username, url):
                item = {"username": username, "url": url, "tipo": "perfil"}
                media: list[dict] = []
                try:
                    r = self.http_client.get(url)
                    if r.ok:
                        media.append(
                            {
                                "filename": f"tiktok-{username}.html",
                                "content_type": r.headers.get("content-type", "text/html").split(";")[0].strip(),
                                "content_b64": base64.b64encode(r.content).decode("ascii"),
                            }
                        )
                except Exception:  # noqa: BLE001, S110
                    pass
                results.append(make_result(intent, source=self.name, raw_payload=item, media=media))

        return results[:5]

    def _exists_via_requests(self, username: str, url: str) -> bool:
        try:
            response = self.http_client.get(url)
        except Exception as exc:  # noqa: BLE001
            logger.warning("tiktok_profile_request_failed", url=url, error=str(exc))
            return False
        if not response.ok:
            return False
        # TikTok serves a 200 even for non-existent handles; check the
        # canonical username appears in the body.
        return username.lower() in response.text.lower()

    def _exists_via_render(self, username: str, url: str) -> bool:
        render = getattr(self.http_client, "render", None)
        if render is None:
            return False
        try:
            html = render(url)
        except Exception as exc:  # noqa: BLE001
            logger.warning("tiktok_render_failed", url=url, error=str(exc))
            return False
        if not html:
            return False
        # Same heuristic as the requests-path: confirm the canonical
        # username appears in the post-JS DOM. TikTok renders the handle
        # into the profile header, so a plain substring check is enough.
        return username.lower() in html.lower()
