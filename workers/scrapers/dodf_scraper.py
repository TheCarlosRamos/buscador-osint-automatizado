"""Diário Oficial do Distrito Federal scraper.

Queries the DODF search portal's XHR backend (``POST /dodf/materia/listar``
— the same JSON endpoint the Angular SPA at ``/dodf/materia/busca`` calls)
and builds canonical ``/dodf/materia/visualizar`` links from the returned
matérias. There is **no synthetic demo fallback**: fabricated URLs pointed
nowhere (HTTP 404 / DODF homepage), creating false-positive evidence and
breaking the chain of custody (issue #377). An empty search returns ``[]``.

Resolves issue #381: the previous implementation did a plain ``GET`` of the
SPA shell, which served no server-rendered result links, so the scraper
returned ``[]`` in practice. The portal's real search runs server-side via
the ``materia/listar`` endpoint; we consume its JSON directly.

The endpoint is queried with ``tpBusca=contexto`` (all query tokens present
anywhere in the publication — ``tpLocalBusca=tudo``), not ``exata``: a person
rarely appears in the gazette as the exact contiguous name an investigator
types (middle names abbreviated, generational suffixes dropped, ordering
changed). Exact-phrase matching silently returned ``[]`` for those. A
client-side name filter (:func:`_matches_query`, mirroring the DOU scraper)
then keeps only matérias whose title/excerpt carry the given name **and** the
most distinctive surname token, dropping the ``contexto`` false positives
where the query's tokens belong to *different* people in the same name list.
Each hit's ``source_url`` opens the specific matéria, never the homepage or
the search page.

Supports CPF queries, so ``requires_role="SUPERVISOR"``: the orchestration
filter drops this plugin for INVESTIGATOR callers without a warrant.
"""

from __future__ import annotations

import base64
import json
import re
import unicodedata
from typing import Any
from urllib.parse import urlencode

import structlog

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import scraper_plugin
from workers.shared.result_adapter import make_result
from workers.shared.url_utils import is_valid_public_url

logger = structlog.get_logger(__name__)

_BASE_URL = "https://www.dodf.df.gov.br"
_LISTAR_API_URL = f"{_BASE_URL}/dodf/materia/listar"
_VISUALIZAR_URL = f"{_BASE_URL}/dodf/materia/visualizar"
_MAX_RESULTS = 5
# ``contexto`` = all query tokens present anywhere (vs ``exata`` = exact
# contiguous phrase). Exact-phrase missed people whose name appears in a
# non-contiguous/variant form; ``contexto`` recalls them and
# :func:`_matches_query` re-filters for precision client-side.
_TP_BUSCA = "contexto"
# Low-signal connectives dropped before picking the name anchor tokens.
_QUERY_STOPWORDS = frozenset({"de", "da", "do", "dos", "das", "e", "o", "a", "os", "as"})
_USER_AGENT = (
    "Mozilla/5.0 (compatible; BuscadorOSINT/1.0; "
    "+https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1)"
)


@scraper_plugin(name="dodf", supports=["NAME", "CPF"], requires_role="SUPERVISOR")
class DODFScraper(BaseScraper):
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
                        fname = (item.get("slug") or "materia")[:64] or "materia"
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
        payload = {
            "termo": q,
            "tpLocalBusca": "tudo",
            "tpJornal": "Todos",
            "tpSecao": "Todas",
            "tpBusca": _TP_BUSCA,
            "pagina": "1",
            "listarFiltrosMaterias": "false",
            "tpPlatform": "desktop",
        }
        try:
            response = self.http_client.post(
                _LISTAR_API_URL,
                data=payload,
                headers={
                    "User-Agent": _USER_AGENT,
                    "Accept": "application/json, text/javascript, */*; q=0.01",
                    "X-Requested-With": "XMLHttpRequest",
                },
                timeout=30.0,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("dodf_search_request_failed", url=_LISTAR_API_URL, error=str(exc))
            return []
        if not response.ok:
            logger.warning(
                "dodf_search_http_error",
                url=_LISTAR_API_URL,
                status=getattr(response, "status_code", None),
            )
            return []

        materias = _extract_materias(response.text)
        if materias is None:
            logger.warning("dodf_search_parse_failed", url=_LISTAR_API_URL)
            return []

        seen: set[str] = set()
        results: list[dict[str, Any]] = []
        rejected_irrelevant = 0
        for materia in materias:
            co_materia = materia.get("co_materia")
            slug = str(materia.get("slug", "")).strip()
            if co_materia in (None, "") or not slug:
                continue

            title = _clean_title(str(materia.get("ds_titulo") or "")) or _deslugify(slug)
            # ``contexto`` matches tokens anywhere in the publication, so a name
            # list mentioning the query's tokens across *different* people slips
            # through. Re-filter on the title + excerpt so only matérias that
            # actually name the target survive (#381).
            excerpt = _strip_html(str(materia.get("tx_resumo") or ""))
            if not _matches_query(q, title, excerpt):
                rejected_irrelevant += 1
                continue

            full_url = f"{_VISUALIZAR_URL}?" + urlencode({"co_data": co_materia, "p": slug, "busca": _TP_BUSCA})
            if not is_valid_public_url(full_url) or full_url in seen:
                continue
            seen.add(full_url)

            results.append(
                {
                    "title": title[:100],
                    "url": full_url,
                    "slug": slug,
                    "tipo": "diario_oficial",
                }
            )
            if len(results) >= _MAX_RESULTS:
                break

        if rejected_irrelevant:
            logger.info(
                "dodf_search_relevance_filter",
                query=q,
                rejected_irrelevant=rejected_irrelevant,
                accepted=len(results),
            )
        elif materias and not results:
            logger.warning("dodf_search_no_valid_hits", query=q, raw_count=len(materias))
        return results


def _normalize(text: str) -> str:
    """Lowercase + strip accents so "joão" and "Joao" compare equal — the DODF
    ``contexto`` search is itself accent-insensitive."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return folded.lower()


def _strip_html(text: str) -> str:
    """Drop the ``<strong>`` highlight tags the excerpt is wrapped in."""
    return re.sub(r"<[^>]+>", " ", text)


def _query_tokens(q: str) -> list[str]:
    return [token for token in re.split(r"\s+", _normalize(q).strip()) if token]


def _significant_tokens(tokens: list[str]) -> list[str]:
    return [token for token in tokens if len(token) >= 4 and token not in _QUERY_STOPWORDS]


def _matches_query(q: str, title: str, excerpt: str) -> bool:
    """Whether a matéria genuinely names the target (mirrors the DOU scraper).

    Single-token / numeric (CPF) queries keep substring matching. Multi-word
    NAME queries require the first significant token **and** the longest
    significant token (typically given name + most distinctive surname) — so
    variants like "Mauricio Fernandes Gomes Filho" still match a search for
    "Mauricio Machado Fernandes Filho", while a name list that merely scatters
    those tokens across different people is dropped.
    """
    blob = _normalize(f"{title} {excerpt}")
    tokens = _query_tokens(q)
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


def _extract_materias(body: str) -> list[dict[str, Any]] | None:
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, TypeError):
        return None
    materias = payload.get("listaMaterias")
    if not isinstance(materias, list):
        return None
    return materias


def _clean_title(title: str) -> str:
    """Drop DODF's source-side encoding garbage and collapse whitespace.

    The ``materia/listar`` endpoint serves some title fields with embedded
    U+FFFD replacement characters (corrupted accents in the upstream data, not
    a transport issue on our side). Strip them so the dossier never shows
    "" glyphs; the canonical URL is built from the clean ASCII ``slug``.
    """
    cleaned = title.replace("�", "")
    return re.sub(r"\s+", " ", cleaned).strip()


def _deslugify(slug: str) -> str:
    """Human-readable fallback title from the ASCII slug when the upstream
    title is empty or entirely encoding garbage."""
    words = [w for w in slug.split("-") if w]
    return " ".join(word.capitalize() for word in words)
