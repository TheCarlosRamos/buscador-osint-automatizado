"""TikTok scraper — public profile lookup.

Migrated from ``web_crawlers_/backend/scrapers/tiktok/scraper.py``. The
prototype's Playwright fallback for full profile rendering is dropped
here — tracked as a follow-up. The requests-only path returns a
profile-existence + basic-metadata signal, enough for the dossier
"saw a hit" indicator.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

import structlog

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_results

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
    requires_residential_proxy=True,
)
class TikTokScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []

        results: list[dict[str, Any]] = []
        for username in _username_candidates(value):
            url = _PROFILE_URL.format(username=username)
            try:
                response = self.http_client.get(url)
            except Exception as exc:  # noqa: BLE001
                logger.warning("tiktok_profile_request_failed", url=url, error=str(exc))
                continue
            if not response.ok:
                continue
            # TikTok serves a 200 even for non-existent handles; check the
            # canonical username appears in the body.
            if username.lower() not in response.text.lower():
                continue
            results.append(
                {
                    "username": username,
                    "url": url,
                    "tipo": "perfil",
                }
            )

        return make_results(intent, source=self.name, items=results[:5])
