"""LinkedIn scraper — public profile lookup by name candidate slugs.

Migrated from ``web_crawlers_/backend/scrapers/linkedin/scraper.py``. The
prototype had an additional Playwright fallback that rendered JS-heavy
profile pages; that path is deliberately omitted here and tracked in a
follow-up issue so this commit stays scoped to the requests-only port.
The prototype's username-candidate generation logic survives unchanged.

Issue #314 — multidimensional relevance scoring (name + location + employer)
filters out profiles that match a username slug but belong to a different
person with a similar name.
"""

from __future__ import annotations

import base64
import json
import os
import re
import unicodedata
from typing import Any

import structlog
from rapidfuzz import fuzz

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result

logger = structlog.get_logger(__name__)

# Thresholds are env-overridable so deployments can tune precision/recall
# without a code change (project standard: env/Vault config).
MIN_RELEVANCE_SCORE = float(os.getenv("LINKEDIN_MIN_RELEVANCE_SCORE", "0.60"))
MIN_NAME_SCORE = float(os.getenv("LINKEDIN_MIN_NAME_SCORE", "0.75"))
_WEIGHT_NAME = 0.50
_WEIGHT_LOCATION = 0.25
_WEIGHT_EMPLOYER = 0.25
# Below this length an employer name is too short for partial_ratio to be
# discriminating — it would substring-match almost any headline.
_MIN_EMPLOYER_MATCH_LEN = 4


def _slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9-]", "", text.lower().replace(" ", "-"))


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", text.lower().strip())


def _text_similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return fuzz.token_set_ratio(_normalize(left), _normalize(right)) / 100.0


def _employer_overlap(expected: str, profile_employer: str, headline: str) -> float:
    if not expected:
        return 0.0
    direct = _text_similarity(expected, profile_employer)
    normalized_expected = _normalize(expected)
    # partial_ratio rewards substring hits in the headline, but for very short
    # employer names it matches almost anything — only trust it when the
    # expected name is long enough to be distinctive.
    if len(normalized_expected) < _MIN_EMPLOYER_MATCH_LEN:
        return direct
    haystack = f"{profile_employer} {headline}".strip()
    if not haystack:
        return direct
    return max(direct, fuzz.partial_ratio(normalized_expected, _normalize(haystack)) / 100.0)


def compute_relevance_score(
    *,
    query_name: str,
    query_location: str | None,
    query_employer: str | None,
    profile_name: str,
    profile_location: str,
    profile_employer: str,
    profile_headline: str,
) -> tuple[float, dict[str, float]]:
    """Return ``(score, components)`` for a LinkedIn profile match.

    ``score`` is the 0.0–1.0 weighted relevance; ``components`` maps each
    scored dimension (``name`` and, when queried, ``location``/``employer``)
    to its raw 0.0–1.0 similarity, so callers can gate on a single dimension
    without recomputing and persist the breakdown for explainability.
    """
    scores: dict[str, float] = {"name": _text_similarity(query_name, profile_name)}
    weights: dict[str, float] = {"name": _WEIGHT_NAME}

    if query_location:
        scores["location"] = _text_similarity(query_location, profile_location)
        weights["location"] = _WEIGHT_LOCATION
    if query_employer:
        scores["employer"] = _employer_overlap(query_employer, profile_employer, profile_headline)
        weights["employer"] = _WEIGHT_EMPLOYER

    total_weight = sum(weights.values())
    score = round(sum(scores[key] * weights[key] for key in scores) / total_weight, 3)
    return score, scores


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


def _extract_location(person: dict[str, Any]) -> str:
    address = person.get("address")
    if not isinstance(address, dict):
        return ""
    parts = [
        str(address.get("addressLocality") or "").strip(),
        str(address.get("addressRegion") or "").strip(),
        str(address.get("addressCountry") or "").strip(),
    ]
    return ", ".join(part for part in parts if part)


def _extract_employer(person: dict[str, Any]) -> str:
    works_for = person.get("worksFor")
    if isinstance(works_for, dict):
        return str(works_for.get("name") or "").strip()
    if isinstance(works_for, list):
        names = [str(entry.get("name") or "").strip() for entry in works_for if isinstance(entry, dict)]
        return ", ".join(name for name in names if name)
    return ""


# LinkedIn fingerprints and blocks datacenter ASNs (challenge/login wall), so a
# residential egress is mandatory — without it every request returns a
# login/challenge page and the scraper yields nothing. ``requires_residential_proxy``
# gates the plugin out of orchestration when no pool is configured (#384/#400),
# instead of dispatching it to fail silently. Slim (``needs_browser=False``): the
# public profile endpoints are fetched over HTTP via the residential ProxyClient,
# no headed browser required.
@scraper_plugin(
    name="linkedin",
    supports=["NAME"],
    requires_role="INVESTIGATOR",
    requires_residential_proxy=True,
)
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

        query_location = str(intent.get("location") or "").strip() or None
        query_employer = str(intent.get("employer") or "").strip() or None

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
            if not data:
                continue

            score, components = compute_relevance_score(
                query_name=value,
                query_location=query_location,
                query_employer=query_employer,
                profile_name=str(data.get("name") or ""),
                profile_location=str(data.get("location") or ""),
                profile_employer=str(data.get("employer") or ""),
                profile_headline=str(data.get("headline") or ""),
            )
            if score < MIN_RELEVANCE_SCORE or components["name"] < MIN_NAME_SCORE:
                # LGPD data minimization: do not log the rejected (non-target)
                # person's name. username + score are enough to debug a rejection.
                logger.info(
                    "linkedin_profile_rejected_low_score",
                    username=username,
                    score=score,
                )
                continue

            data["relevance_score"] = score
            data["relevance_breakdown"] = components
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
                "location": _extract_location(person),
                "employer": _extract_employer(person),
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
