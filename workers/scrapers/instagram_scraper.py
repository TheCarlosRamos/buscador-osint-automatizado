"""Instagram scraper — username existence check.

Migrated from ``web_crawlers_/backend/scrapers/instagram/scraper.py``.
The prototype hit ``/<username>/`` and inferred existence from the
status code; same approach here. EMAIL queries get the local-part
treated as the username.
"""

from __future__ import annotations

from typing import Any

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_results

_PROFILE_URL = "https://www.instagram.com/{username}/"


@scraper_plugin(
    name="instagram",
    supports=["NAME", "EMAIL"],
    requires_role="INVESTIGATOR",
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
        try:
            response = self.http_client.get(url)
        except Exception:  # noqa: BLE001
            return []

        if response.status_code not in (200, 302):
            return []

        return make_results(
            intent,
            source=self.name,
            items=[
                {
                    "username": value,
                    "url": url,
                    "exists": response.status_code == 200,
                    "tipo": "perfil",
                }
            ],
        )
