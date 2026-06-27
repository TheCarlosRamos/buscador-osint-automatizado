"""Diário Oficial da União scraper — migrated from ``web_crawlers_/backend/scrapers/dou/scraper.py``.

Queries the Imprensa Nacional ``/consulta/-/buscar/dou`` endpoint (the same
XHR backend used by https://www.in.gov.br/consulta/) and returns canonical
publication links from the embedded ``jsonArray``. There is **no synthetic
demo fallback**: fabricated URLs pointed nowhere, creating false-positive
evidence and breaking the chain of custody (issue #377).

Request parameters mirror the public consulta UI
(``q``, ``s=todos``, ``exactDate=all``). Each API hit already matched the
query in the gazette text; the scraper only validates ``urlTitle``, builds
``https://www.in.gov.br/web/dou/-/…`` links, and caps at
:data:`_MAX_RESULTS` results.

Supports CPF queries, so ``requires_role="SUPERVISOR"``: the orchestration
filter drops this plugin for INVESTIGATOR callers without a warrant.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

import structlog

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result
from workers.shared.url_utils import is_valid_public_url

logger = structlog.get_logger(__name__)

_QUERY_STOPWORDS = frozenset({"de", "da", "do", "dos", "das", "e", "o", "a", "os", "as"})
_MAX_RESULTS = 5
_MAX_PAGES = 3
_CONSULTA_API_URL = "https://www.in.gov.br/consulta/-/buscar/dou"
_PUBLICATION_BASE_URL = "https://www.in.gov.br/web/dou/-/"
_SCRIPT_PARAMS_ID = "_br_com_seatecnologia_in_buscadou_BuscaDouPortlet_params"
_USER_AGENT = (
    "Mozilla/5.0 (compatible; BuscadorOSINT/1.0; "
    "+https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1)"
)


@scraper_plugin(name="dou", supports=["NAME", "CPF"], requires_role="SUPERVISOR")
class DOUScraper(BaseScraper):
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        value = str(intent.get("value", "")).strip()
        if not value:
            return []
        results = []
        for item in self._search_real(value):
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
            results.append(make_result(intent, source=self.name, raw_payload=item, media=media))
        return results

    def _search_real(self, q: str) -> list[dict[str, Any]]:
        params: list[tuple[str, str]] = [
            ("q", _build_api_query(q)),
            ("s", "todos"),
            ("exactDate", "all"),
            ("sortType", "0"),
        ]

        raw_items: list[dict[str, Any]] = []
        last_item: dict[str, Any] | None = None
        for page_num in range(_MAX_PAGES):
            page_params = list(params)
            if page_num > 0 and last_item:
                page_params.extend(
                    [
                        ("id", str(last_item.get("id", ""))),
                        ("displayDate", str(last_item.get("display_date_sortable", ""))),
                        ("newPage", str(page_num + 1)),
                        ("currentPage", str(page_num)),
                    ]
                )

            try:
                response = self.http_client.get(
                    _CONSULTA_API_URL,
                    params=page_params,
                    headers={"User-Agent": _USER_AGENT, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8"},
                    timeout=30.0,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("dou_search_request_failed", url=_CONSULTA_API_URL, error=str(exc))
                break
            if not response.ok:
                logger.warning(
                    "dou_search_http_error",
                    url=_CONSULTA_API_URL,
                    status=getattr(response, "status_code", None),
                )
                break

            page_items = self._extract_json_array(response.text)
            if page_items is None:
                logger.warning("dou_search_parse_failed", url=_CONSULTA_API_URL, page=page_num + 1)
                break
            if not page_items:
                break

            raw_items.extend(page_items)
            last_item = _pagination_cursor(page_items[-1])

            filtered = self._filter_results(q, raw_items)
            if len(filtered) >= _MAX_RESULTS:
                return filtered
            if len(page_items) < 20:
                break

        return self._filter_results(q, raw_items)

    @staticmethod
    def _extract_json_array(html: str) -> list[dict[str, Any]] | None:
        raw_json = DOUScraper._read_script_payload(html)
        if not raw_json:
            return None
        try:
            payload = json.loads(raw_json)
        except json.JSONDecodeError:
            return None
        json_array = payload.get("jsonArray")
        if not isinstance(json_array, list):
            return None
        return json_array

    @staticmethod
    def _read_script_payload(html: str) -> str | None:
        from bs4 import BeautifulSoup  # noqa: PLC0415

        soup = BeautifulSoup(html, "html.parser")
        script_tag = soup.find("script", id=_SCRIPT_PARAMS_ID)
        if script_tag is not None and script_tag.contents:
            raw_json = str(script_tag.contents[0]).strip()
            if raw_json:
                return raw_json

        match = re.search(
            rf'id=["\']{_SCRIPT_PARAMS_ID}["\'][^>]*>(.*?)</script>',
            html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if match is None:
            return None
        raw_json = match.group(1).strip()
        return raw_json or None

    def _filter_results(self, q: str, raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        q_lower = q.lower().strip()
        seen: set[str] = set()
        results: list[dict[str, Any]] = []
        rejected_irrelevant = 0

        for item in raw_items:
            url_title = str(item.get("urlTitle", "")).strip()
            if not url_title:
                continue

            plain_title = _strip_html(str(item.get("title", ""))).strip()
            plain_content = _strip_html(str(item.get("content", "")))
            if q_lower and not _matches_query(q_lower, plain_title, plain_content):
                rejected_irrelevant += 1
                continue

            full_url = f"{_PUBLICATION_BASE_URL}{url_title}"
            if not is_valid_public_url(full_url) or full_url in seen:
                continue
            seen.add(full_url)
            results.append(
                {
                    "title": (plain_title or url_title)[:100],
                    "url": full_url,
                    "tipo": "diario_oficial",
                }
            )
            if len(results) >= _MAX_RESULTS:
                break

        if rejected_irrelevant:
            logger.info(
                "dou_search_title_filter",
                query=q,
                rejected_irrelevant=rejected_irrelevant,
                accepted=len(results),
            )
        elif raw_items and not results:
            logger.warning(
                "dou_search_no_relevant_hits",
                query=q,
                raw_count=len(raw_items),
            )
        return results


def _build_api_query(q: str) -> str:
    """Build the consulta ``q`` parameter for the Imprensa Nacional index.

    Single-token queries pass through unchanged. Multi-word NAME queries use
    the longest significant token (typically the surname or a distinctive term)
    so the API returns the same broad result set as a targeted manual search,
    while :func:`_matches_query` enforces given-name + anchor precision on each
    hit. Forced phrase quotes are stripped when callers pass them explicitly.
    """
    cleaned = q.strip()
    if cleaned.startswith('"') and cleaned.endswith('"') and len(cleaned) >= 2:
        cleaned = cleaned[1:-1].strip()
    tokens = _query_tokens(cleaned)
    if len(tokens) <= 1:
        return cleaned
    significant = _significant_tokens(tokens)
    if not significant:
        return cleaned
    if len(significant) == 1:
        return significant[0]
    return max(significant, key=len)


def _query_tokens(q: str) -> list[str]:
    return [token for token in re.split(r"\s+", q.strip().lower()) if token]


def _significant_tokens(tokens: list[str]) -> list[str]:
    return [token for token in tokens if len(token) >= 4 and token not in _QUERY_STOPWORDS]


def _matches_query(q_lower: str, plain_title: str, plain_content: str) -> bool:
    """Decide whether an API hit is relevant to the investigator query.

    Single-token and numeric queries keep substring matching. Multi-word NAME
    queries require the first significant token plus the longest significant
    token (typically given name + surname), so middle names and minor OCR typos
    in the gazette text do not discard otherwise valid hits.
    """
    blob = f"{plain_title} {plain_content}".lower()
    tokens = _query_tokens(q_lower)
    if not tokens:
        return True
    if len(tokens) == 1 or tokens[0].isdigit():
        return tokens[0] in blob

    significant = _significant_tokens(tokens)
    if not significant:
        return any(token in blob for token in tokens)
    if len(significant) == 1:
        return significant[0] in blob

    first_token = significant[0]
    anchor_token = max(significant, key=len)
    return first_token in blob and anchor_token in blob


def _pagination_cursor(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": item.get("classPK", item.get("id", "")),
        "display_date_sortable": item.get("displayDateSortable", ""),
    }


def _strip_html(text: str) -> str:
    from bs4 import BeautifulSoup  # noqa: PLC0415

    return BeautifulSoup(text, "html.parser").get_text(" ", strip=True)
