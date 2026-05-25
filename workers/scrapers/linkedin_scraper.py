"""LinkedIn scraper — public profile lookup by name candidate slugs.

Migrated from ``web_crawlers_/backend/scrapers/linkedin/scraper.py``. The
prototype had an additional Playwright fallback that rendered JS-heavy
profile pages; that path is deliberately omitted here and tracked in a
follow-up issue so this commit stays scoped to the requests-only port.
The prototype's username-candidate generation logic survives unchanged.
"""

from __future__ import annotations

import base64
import json
import re
import unicodedata
from typing import Any

import structlog

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result

logger = structlog.get_logger(__name__)


def _slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9-]", "", text.lower().replace(" ", "-"))


def _username_candidates(name: str) -> list[str]:
    parts = name.strip().split()
    if not parts:
        return []
    slugged = [_slugify(p) for p in parts]
    first = slugged[0]
    last = slugged[-1] if len(slugged) > 1 else ""
    candidates: list[str] = []
    if last:
        candidates.extend(
            [
                f"{first}-{last}",
                f"{first[0]}-{last}" if first else "",
                f"{first}.{last}",
                f"{first}{last}",
            ],
        )
    candidates.append(first)
    seen: set[str] = set()
    unique: list[str] = []
    for c in candidates:
        if c and c not in seen:
            seen.add(c)
            unique.append(c)
    return unique[:3]


@scraper_plugin(name="linkedin", supports=["NAME"], requires_role="INVESTIGATOR")
class LinkedInScraper(BaseScraper):
    BASE_URL = "https://www.linkedin.com/in/{username}"

    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []
        # bs4 is a heavy import — defer until we know the call is going
        # to do real work so an empty-value invocation can return [] in
        # an environment without bs4 installed (issue #233).
        from bs4 import BeautifulSoup  # noqa: PLC0415

        results: list[dict[str, Any]] = []
        for username in _username_candidates(value):
            url = self.BASE_URL.format(username=username)
            try:
                response = self.http_client.get(
                    url,
                    headers={"Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8"},
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("linkedin_profile_request_failed", url=url, error=str(exc))
                continue
            if not response.ok:
                continue

            data = self._parse_html(response.text, url, username, BeautifulSoup)
            if data:
                media = [
                    {
                        "filename": f"linkedin-{username}.html",
                        "content_type": response.headers.get("content-type", "text/html").split(";")[0].strip(),
                        "content_b64": base64.b64encode(response.content).decode("ascii"),
                    }
                ]
                results.append(make_result(intent, source=self.name, raw_payload=data, media=media))

        return results[:5]

    def _parse_html(
        self,
        html: str,
        profile_url: str,
        username: str,
        beautiful_soup: Any,
    ) -> dict[str, Any] | None:
        """Extract the JSON-LD blob LinkedIn injects on public profiles."""
        soup = beautiful_soup(html, "html.parser")
        for script in soup.find_all("script", {"type": "application/ld+json"}):
            try:
                data = json.loads(script.string or "{}")
            except json.JSONDecodeError:
                continue

            person = self._extract_person(data)
            if person is None:
                continue
            return {
                "username": username,
                "url": profile_url,
                "name": person.get("name"),
                "headline": person.get("description") or person.get("jobTitle"),
                "tipo": "perfil",
            }
        return None

    @staticmethod
    def _extract_person(data: dict[str, Any]) -> dict[str, Any] | None:
        if data.get("@type") == "Person":
            return data
        graph = data.get("@graph") or []
        for entry in graph:
            if isinstance(entry, dict) and entry.get("@type") == "Person":
                return entry
        return None
