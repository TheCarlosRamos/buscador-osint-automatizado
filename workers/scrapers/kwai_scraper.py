"""Kwai scraper — public profile lookup.

Migrated from ``web_crawlers_/backend/scrapers/kwai/scraper.py``. The
prototype tried the unofficial ``/rest/n/feed/profile/photolist`` API
first and fell back to scraping the public HTML profile page; both
paths preserved here. Playwright fallback omitted (follow-up).
"""

from __future__ import annotations

import base64
import json
import re
import unicodedata
from typing import Any

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result

_API_URL = "https://www.kwai.com/rest/n/feed/profile/photolist"
_PROFILE_URL = "https://www.kwai.com/@{username}"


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
            [f"{first}.{last}", f"{first}_{last}", f"{first}{last}", first, last],
        )

    seen: set[str] = set()
    unique: list[str] = []
    for candidate in candidates:
        if candidate and candidate not in seen:
            seen.add(candidate)
            unique.append(candidate)
    return unique[:3]


@scraper_plugin(name="kwai", supports=["NAME"], requires_role="INVESTIGATOR")
class KwaiScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []

        results = []
        for username in _username_candidates(value):
            data = self._fetch_api(username) or self._fetch_html(username)
            if data:
                url = data.get("url", "")
                media: list[dict] = []
                if url:
                    try:
                        r = self.http_client.get(url)
                        if r.ok:
                            media.append(
                                {
                                    "filename": f"kwai-{username}.html",
                                    "content_type": r.headers.get("content-type", "text/html").split(";")[0].strip(),
                                    "content_b64": base64.b64encode(r.content).decode("ascii"),
                                }
                            )
                    except Exception:  # noqa: BLE001, S110
                        pass
                results.append(make_result(intent, source=self.name, raw_payload=data, media=media))

        return results[:5]

    def _fetch_api(self, username: str) -> dict[str, Any] | None:
        try:
            response = self.http_client.get(_API_URL, params={"userId": username, "count": 1})
        except Exception:  # noqa: BLE001
            return None
        if not response.ok:
            return None
        try:
            data = json.loads(response.text)
        except json.JSONDecodeError:
            return None
        user = data.get("user") or data.get("userProfile") or {}
        if not user:
            return None
        return {
            "username": username,
            "url": _PROFILE_URL.format(username=username),
            "display_name": user.get("user_name") or user.get("nickname"),
            "followers": user.get("fan") or user.get("followers"),
            "tipo": "perfil",
        }

    def _fetch_html(self, username: str) -> dict[str, Any] | None:
        url = _PROFILE_URL.format(username=username)
        try:
            response = self.http_client.get(url, headers={"Referer": "https://www.kwai.com/"})
        except Exception:  # noqa: BLE001
            return None
        if not response.ok or username.lower() not in response.text.lower():
            return None
        return {"username": username, "url": url, "tipo": "perfil"}
