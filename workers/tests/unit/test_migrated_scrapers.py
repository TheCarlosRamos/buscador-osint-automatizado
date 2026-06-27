"""Unit tests for the 10 scrapers migrated from ``web_crawlers_/`` (#23).

Each test focuses on the structural contract the migration must
preserve: decorator metadata is correct, ``search`` is callable on a
plain :class:`BaseScraper` subclass, and the returned shape conforms to
``backend/src/etl/schemas.py:ScraperResult`` so the existing ETL chain
consumes them. Per-source HTML parsing is exercised at the smoke-test
layer (``@pytest.mark.smoke``); CI runs only the unit tier.

Issue #233 — tests that exercise real HTML parsing call
``pytest.importorskip("bs4")`` at the top of the test body. CI installs
``beautifulsoup4`` from ``workers/pyproject.toml`` so those tests run;
local devs without the workers' venv set up see them skip cleanly
rather than fail with ``ModuleNotFoundError``. The empty-value
short-circuit test below (``test_empty_intent_value_returns_empty_for_all``)
runs unconditionally — every scraper short-circuits before importing
bs4 so the test passes even when bs4 isn't installed.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from workers.shared.proxy_client import ProxyResponse
from workers.shared.registry import get_plugin
from workers.shared.url_utils import is_valid_public_url

_IMPORT_BS4_REASON = "install workers deps: cd workers && uv pip install -e '.[dev]'"


def _make_response(status_code: int = 200, *, text: str = "", headers: dict | None = None) -> ProxyResponse:
    return ProxyResponse(
        status_code=status_code,
        text=text,
        content=text.encode("utf-8"),
        url="https://example.test",
        headers=headers or {},
    )


def _dou_consulta_html(items: list[dict]) -> str:
    """Build HTML mimicking the Imprensa Nacional consulta XHR response."""
    payload = json.dumps({"jsonArray": items})
    return (
        "<html><body>"
        f'<script id="_br_com_seatecnologia_in_buscadou_BuscaDouPortlet_params">{payload}</script>'
        "</body></html>"
    )


def _dodf_listar_json(materias: list[dict]) -> str:
    """Build the JSON the DODF ``materia/listar`` XHR endpoint returns."""
    return json.dumps(
        {
            "type": "success",
            "result": True,
            "listaMaterias": materias,
            "totalMaterias": len(materias),
            "totalPaginas": 1,
            "pagina": 1,
        }
    )


def _http_client(*responses, render: object = None) -> MagicMock:
    """Build a stub HTTP client.

    ``render`` defaults to ``None`` so the browser-fallback plugins skip
    the Playwright path under unit tests (a bare ``MagicMock()`` would
    auto-generate a truthy ``render`` attribute and accidentally exercise
    the headed-image branch). Tests that *want* to drive the render path
    pass an explicit ``render=`` callable or stubbed string.
    """
    client = MagicMock()
    if len(responses) == 1:
        client.get.return_value = responses[0]
        client.post.return_value = responses[0]
    else:
        seq = list(responses)
        client.get.side_effect = lambda *a, **kw: seq.pop(0) if seq else _make_response(404)
        client.post.side_effect = lambda *a, **kw: seq.pop(0) if seq else _make_response(404)
    # Either install a concrete render double or strip the attribute so
    # ``getattr(client, "render", None)`` resolves to None.
    if render is None:
        del client.render
    elif callable(render):
        client.render = MagicMock(side_effect=render)
    else:
        client.render = MagicMock(return_value=render)
    return client


def _import_all_plugins():
    """Trigger registration for every migrated plugin module."""
    import workers.scrapers.dodf_scraper  # noqa: F401, PLC0415
    import workers.scrapers.dou_scraper  # noqa: F401, PLC0415
    import workers.scrapers.facebook_scraper  # noqa: F401, PLC0415
    import workers.scrapers.google_scraper  # noqa: F401, PLC0415
    import workers.scrapers.instagram_scraper  # noqa: F401, PLC0415
    import workers.scrapers.jusbrasil_scraper  # noqa: F401, PLC0415
    import workers.scrapers.kwai_scraper  # noqa: F401, PLC0415
    import workers.scrapers.linkedin_scraper  # noqa: F401, PLC0415
    import workers.scrapers.tiktok_scraper  # noqa: F401, PLC0415
    import workers.scrapers.wikipedia_scraper  # noqa: F401, PLC0415


@pytest.mark.unit
@pytest.mark.parametrize(
    "name,expected_role,expected_browser,expected_residential",
    [
        # Civic-data sources — work via Tor MVP today.
        ("wikipedia", "INVESTIGATOR", False, False),
        ("dou", "SUPERVISOR", False, False),
        ("dodf", "SUPERVISOR", False, False),
        ("kwai", "INVESTIGATOR", False, False),
        # Slim sources that still need a residential egress — LinkedIn (login
        # wall) and Jusbrasil (Cloudflare) block datacenter ASNs, so they are
        # gated on ``RESIDENTIAL_PROXY_ENABLED`` (#384/#400) even though they
        # run over HTTP (``needs_browser=False``), not the headed browser.
        ("jusbrasil", "INVESTIGATOR", False, True),
        ("linkedin", "INVESTIGATOR", False, True),
        # Targets that block Tor + datacenter ASNs — gated on #198 + the
        # ``RESIDENTIAL_PROXY_ENABLED`` flag. ``needs_browser=True`` so the
        # orchestration layer routes them to the ``scrapers-headed`` queue
        # served by the Playwright image (Dockerfile.headed).
        ("instagram", "INVESTIGATOR", True, True),
        ("tiktok", "INVESTIGATOR", True, True),
        ("facebook", "INVESTIGATOR", True, True),
        ("google", "SUPERVISOR", True, True),
    ],
)
def test_decorator_metadata(name, expected_role, expected_browser, expected_residential):
    _import_all_plugins()
    cls = get_plugin(name)
    assert cls is not None, f"plugin {name!r} not registered"
    assert cls.name == name
    assert cls.requires_role == expected_role
    assert cls.needs_browser is expected_browser
    assert cls.requires_residential_proxy is expected_residential
    assert cls.supports, f"{name} declares no supports list"


@pytest.mark.unit
def test_wikipedia_api_path_returns_scraper_results():
    _import_all_plugins()
    cls = get_plugin("wikipedia")
    api_payload = json.dumps(
        {
            "query": {
                "search": [
                    {"title": "Maria da Silva", "pageid": 1, "snippet": "<b>Maria</b> da Silva", "timestamp": ""},
                ],
                "searchinfo": {"totalhits": 1},
            }
        }
    )
    instance = cls(http_client=_http_client(_make_response(text=api_payload)))
    results = instance.search({"type": "NAME", "value": "Maria", "search_id": 7})

    assert len(results) == 1
    row = results[0]
    assert row["source"] == "wikipedia"
    assert row["search_id"] == 7
    assert row["raw_payload"]["title"] == "Maria da Silva"
    assert "<" not in row["raw_payload"]["snippet"]


@pytest.mark.unit
def test_wikipedia_accepts_person_primary_subject():
    _import_all_plugins()
    cls = get_plugin("wikipedia")
    api_payload = json.dumps(
        {
            "query": {
                "search": [
                    {"title": "Maria da Silva", "pageid": 1, "snippet": "<b>Maria</b> da Silva", "timestamp": ""},
                ],
                "searchinfo": {"totalhits": 1},
            }
        }
    )
    person_html = """<html><head><title>Maria da Silva - Wikipédia</title></head><body>"""
    person_html += '<h1 id="firstHeading">Maria da Silva</h1>'
    person_html += '<div class="mw-parser-output"><p>Maria da Silva é uma política brasileira.</p></div>'
    person_html += '<table class="infobox vcard"></table></body></html>'

    instance = cls(
        http_client=_http_client(
            _make_response(text=api_payload),
            _make_response(text=person_html, headers={"content-type": "text/html; charset=UTF-8"}),
        )
    )
    results = instance.search({"type": "NAME", "value": "Maria da Silva"})

    assert len(results) == 1
    assert results[0]["raw_payload"]["title"] == "Maria da Silva"


@pytest.mark.unit
def test_wikipedia_rejects_secondary_mention_pages():
    _import_all_plugins()
    cls = get_plugin("wikipedia")
    api_payload = json.dumps(
        {
            "query": {
                "search": [
                    {
                        "title": "Lista de Políticos Brasileiros",
                        "pageid": 2,
                        "snippet": "<b>Maria</b> da Silva foi mencionada como ex-ministra",
                        "timestamp": "",
                    },
                ],
                "searchinfo": {"totalhits": 1},
            }
        }
    )
    secondary_html = (
        "<html><head><title>Lista de Políticos Brasileiros - Wikipédia</title></head><body>"
        '<h1 id="firstHeading">Lista de Políticos Brasileiros</h1>'
        '<div class="mw-parser-output"><p>Esta página lista políticos brasileiros notáveis.</p>'
        "<p>Maria da Silva aparece como uma menção secundária na lista de ex-ministros.</p>"
        "</div></body></html>"
    )

    instance = cls(
        http_client=_http_client(
            _make_response(text=api_payload),
            _make_response(text=secondary_html, headers={"content-type": "text/html; charset=UTF-8"}),
        )
    )
    results = instance.search({"type": "NAME", "value": "Maria da Silva"})

    assert results == []


@pytest.mark.unit
def test_dou_returns_empty_when_real_search_empty():
    """#377: no synthetic demo fallback — an empty real search yields no fake results."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dou")
    instance = cls(http_client=_http_client(_make_response(404), _make_response(404)))
    results = instance.search({"type": "NAME", "value": "Maria"})

    assert results == []


@pytest.mark.unit
def test_dodf_returns_empty_when_real_search_empty():
    """#377: no synthetic demo fallback — an empty real search yields no fake results."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dodf")
    instance = cls(http_client=_http_client(_make_response(404)))
    results = instance.search({"type": "NAME", "value": "Maria"})
    assert results == []


@pytest.mark.unit
def test_dodf_returns_validated_real_results():
    """A matéria from the listar XHR endpoint becomes a canonical visualizar URL (#381)."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dodf")
    body = _dodf_listar_json(
        [
            {
                "co_materia": 608408,
                "slug": "portaria-n-39-sobre-maria-da-silva",
                "ds_titulo": "PORTARIA N 39 SOBRE MARIA DA SILVA",
                "tx_resumo": "Nomeação de Maria da Silva.",
            }
        ]
    )
    instance = cls(http_client=_http_client(_make_response(text=body)))
    results = instance.search({"type": "NAME", "value": "Maria da Silva"})

    assert len(results) == 1
    url = results[0]["source_url"]
    assert url.startswith("https://www.dodf.df.gov.br/dodf/materia/visualizar?")
    assert "co_data=608408" in url
    assert "p=portaria-n-39-sobre-maria-da-silva" in url
    # Points at a specific matéria — never the homepage or the search page.
    assert "/materia/busca" not in url
    assert is_valid_public_url(url)


@pytest.mark.unit
def test_dodf_matches_partial_name_variant_and_rejects_list_soup():
    """``contexto`` recall + relevance filter: a name variant matches, scattered
    tokens across different people in a list do not (#381)."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dodf")
    body = _dodf_listar_json(
        [
            # Variant of the target: shares the given name + the most distinctive
            # surname (Mauricio + Fernandes) though "Machado" is absent and
            # "Gomes" is extra — a legitimate lead.
            {
                "co_materia": 142860,
                "slug": "edital-n-9-pgdf",
                "ds_titulo": "EDITAL Nº 9 - PGDF",
                "tx_resumo": "10025180, <strong>Mauricio</strong> <strong>Fernandes</strong> Gomes Filho, 17.71",
            },
            # List soup: the query's tokens appear, but spread across different
            # people — no single name carries given name + anchor surname.
            {
                "co_materia": 210505,
                "slug": "entidade-mantenedora",
                "ds_titulo": "ENTIDADE MANTENEDORA",
                "tx_resumo": "Michele Machado Santos, Milton Nascimento Rocha Filho",
            },
        ]
    )
    instance = cls(http_client=_http_client(_make_response(text=body)))
    results = instance.search({"type": "NAME", "value": "Mauricio Machado Fernandes Filho"})

    assert len(results) == 1
    assert "co_data=142860" in results[0]["source_url"]


@pytest.mark.unit
def test_dodf_returns_empty_on_no_materias():
    """A well-formed response with zero matérias yields no fabricated results."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dodf")
    instance = cls(http_client=_http_client(_make_response(text=_dodf_listar_json([]))))
    results = instance.search({"type": "NAME", "value": "Maria"})
    assert results == []


@pytest.mark.unit
def test_dodf_caps_results_at_five():
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dodf")
    body = _dodf_listar_json(
        [
            {
                "co_materia": 600000 + idx,
                "slug": f"portaria-maria-{idx}",
                "ds_titulo": f"PORTARIA {idx}",
                "tx_resumo": "Maria da Silva.",
            }
            for idx in range(8)
        ]
    )
    instance = cls(http_client=_http_client(_make_response(text=body)))
    results = instance.search({"type": "NAME", "value": "Maria"})
    assert len(results) == 5


@pytest.mark.unit
def test_dodf_cleans_corrupted_title_and_dedupes():
    """Upstream U+FFFD garbage is stripped from titles; duplicate matérias collapse."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dodf")
    body = _dodf_listar_json(
        [
            {
                "co_materia": 608309,
                "slug": "edital-de-convocacao-n-072026",
                "ds_titulo": "EDITAL DE CONVOCA��O N� 07/2026",
                "tx_resumo": "Convoca Maria.",
            },
            {
                "co_materia": 608309,
                "slug": "edital-de-convocacao-n-072026",
                "ds_titulo": "EDITAL DE CONVOCA��O N� 07/2026",
                "tx_resumo": "Convoca Maria.",
            },
        ]
    )
    instance = cls(http_client=_http_client(_make_response(text=body)))
    results = instance.search({"type": "NAME", "value": "Maria"})

    assert len(results) == 1  # duplicate co_materia/slug deduped
    assert "�" not in results[0]["raw_payload"]["title"]


@pytest.mark.smoke
def test_dodf_live_listar_api_returns_materia_urls():
    """Acceptance (#381): a term present in DODF yields canonical matéria URLs."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    from workers.scrapers.dodf_scraper import _VISUALIZAR_URL
    from workers.shared.proxy_client import ProxyClient
    from workers.shared.proxy_pool import ProxyPool

    cls = get_plugin("dodf")
    pool = ProxyPool(proxies=[], redis_client=None)
    client = ProxyClient(pool, anonymity_required=False, min_delay_ms=0, max_delay_ms=0)
    results = cls(http_client=client).search({"type": "NAME", "value": "Joao da Silva"})

    assert results, "expected at least one DODF hit for 'Joao da Silva'"
    assert len(results) <= 5
    for row in results:
        url = row["source_url"]
        assert url.startswith(_VISUALIZAR_URL)
        assert "/materia/busca" not in url
        assert is_valid_public_url(url)


@pytest.mark.unit
def test_dou_returns_validated_real_results():
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dou")
    html = _dou_consulta_html(
        [
            {
                "title": "PORTARIA Nº 12345, DE 18 DE JUNHO DE 2026",
                "urlTitle": "portaria-12345-maria",
                "content": "Nomeação de Maria da Silva para cargo comissionado.",
            }
        ]
    )
    instance = cls(http_client=_http_client(_make_response(text=html)))
    results = instance.search({"type": "NAME", "value": "Maria"})

    assert len(results) == 1
    assert results[0]["source_url"] == "https://www.in.gov.br/web/dou/-/portaria-12345-maria"
    assert all(is_valid_public_url(r["source_url"]) for r in results)


@pytest.mark.unit
def test_dou_makes_one_request_and_no_media_fetch():
    """Footprint guard (#384): a search hits in.gov.br exactly once (single page,
    no per-result media GET) so it trips the WAF/rate-limit less often."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dou")
    html = _dou_consulta_html(
        [
            {
                "title": "PORTARIA Nº 12345, DE 18 DE JUNHO DE 2026",
                "urlTitle": "portaria-12345-maria",
                "content": "Nomeação de Maria da Silva para cargo comissionado.",
            }
        ]
    )
    client = _http_client(_make_response(text=html))
    results = cls(http_client=client).search({"type": "NAME", "value": "Maria"})

    assert len(results) == 1
    # No snapshot fetch — evidence is the source_url, media stays empty.
    assert results[0]["media"] == []
    # Exactly one GET to in.gov.br: the single consulta page, nothing more.
    assert client.get.call_count == 1


@pytest.mark.unit
def test_dou_rejects_body_only_matches():
    """Irrelevant excerpts without a headline/highlight match are dropped."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dou")
    html = _dou_consulta_html(
        [
            {
                "title": "PORTARIA Nº 12345, DE 18 DE JUNHO DE 2026",
                "urlTitle": "portaria-12345-maria",
                "content": "Nomeação de Maria da Silva para cargo comissionado.",
            },
            {
                "title": "Edital de Notificação sem relevância",
                "urlTitle": "edital-notificacao-999",
                "content": "Texto genérico sobre licitação sem menção ao alvo.",
            },
            {
                "title": "EDITAL PROGEP/UFMS Nº 84 DE 18 DE JUNHO DE 2026",
                "urlTitle": "edital-progep-84",
                "content": "Trecho com MARA parcialmente coincidente.",
            },
        ]
    )
    instance = cls(http_client=_http_client(_make_response(text=html)))
    results = instance.search({"type": "NAME", "value": "Maria"})

    assert len(results) == 1
    assert results[0]["source_url"] == "https://www.in.gov.br/web/dou/-/portaria-12345-maria"


@pytest.mark.unit
def test_dou_finds_kiperstok_in_excerpt_not_title():
    """Regression: terms like company names appear in the excerpt, not the headline."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dou")
    html = _dou_consulta_html(
        [
            {
                "title": "ATA Nº 35, DE 1º DE OUTUBRO DE 2019",
                "urlTitle": "ata-n-35-de-1-de-outubro-de-2019-224673698",
                "content": "Classificação: Asher Kiperstoka Ramos Bessa",
            }
        ]
    )
    instance = cls(http_client=_http_client(_make_response(text=html)))
    results = instance.search({"type": "NAME", "value": "kiperstok"})

    assert len(results) == 1
    assert results[0]["source_url"] == "https://www.in.gov.br/web/dou/-/ata-n-35-de-1-de-outubro-de-2019-224673698"


@pytest.mark.unit
def test_dou_full_name_matches_kiperstoka_variant_without_middle_name():
    """Full NAME queries must not require the exact phrase when the gazette OCR varies."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dou")
    html = _dou_consulta_html(
        [
            {
                "title": "ATA Nº 35, DE 1º DE OUTUBRO DE 2019",
                "urlTitle": "ata-n-35-de-1-de-outubro-de-2019-224673698",
                "content": "Classificação: Asher Kiperstoka Ramos Bessa",
            },
            {
                "title": "Edital genérico",
                "urlTitle": "edital-notificacao-999",
                "content": "Texto sem menção ao alvo.",
            },
        ]
    )
    instance = cls(http_client=_http_client(_make_response(text=html)))
    results = instance.search({"type": "NAME", "value": "Asher Kiperstok First"})

    assert len(results) == 1
    assert results[0]["source_url"] == "https://www.in.gov.br/web/dou/-/ata-n-35-de-1-de-outubro-de-2019-224673698"


@pytest.mark.unit
def test_dou_caps_results_at_five():
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dou")
    items = [
        {
            "title": f"PORTARIA Nº {idx}, DE 18 DE JUNHO DE 2026",
            "urlTitle": f"portaria-maria-{idx}",
            "content": f"Nomeação de Maria da Silva número {idx}.",
        }
        for idx in range(7)
    ]
    instance = cls(http_client=_http_client(_make_response(text=_dou_consulta_html(items))))
    results = instance.search({"type": "NAME", "value": "Maria"})

    assert len(results) == 5


@pytest.mark.smoke
def test_dou_live_consulta_api_returns_publication_urls():
    """Acceptance: term present in DOU yields canonical publication URLs (not search/home)."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    from workers.scrapers.dou_scraper import _PUBLICATION_BASE_URL
    from workers.shared.proxy_client import ProxyClient
    from workers.shared.proxy_pool import ProxyPool

    cls = get_plugin("dou")
    pool = ProxyPool(proxies=[], redis_client=None)
    client = ProxyClient(pool, anonymity_required=False, min_delay_ms=0, max_delay_ms=0)
    results = cls(http_client=client).search({"type": "NAME", "value": "kiperstok"})

    assert results, "expected at least one DOU hit for kiperstok (present in the official consulta)"
    assert len(results) <= 5
    for row in results:
        url = row["source_url"]
        assert url.startswith(_PUBLICATION_BASE_URL)
        assert "/consulta/" not in url
        assert "/web/guest/pesquisas" not in url
        assert is_valid_public_url(url)


@pytest.mark.unit
def test_dodf_dou_google_have_no_demo_fallback():
    """Regression for #377: the synthetic demo path that fabricated 404 URLs is gone."""
    _import_all_plugins()
    for name in ("dodf", "dou", "google"):
        cls = get_plugin(name)
        assert not hasattr(cls, "_demo_results"), f"{name} still ships a synthetic demo fallback"


@pytest.mark.unit
def test_jusbrasil_extracts_relevant_links():
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("jusbrasil")
    html = """<html><body>
        <a href="/jurisprudencia/12345">Acórdão TJ-DF 12345</a>
        <a href="https://other.example/path">Off-topic</a>
        <a href="/processos/abc">Processo abc</a>
    </body></html>"""
    instance = cls(http_client=_http_client(_make_response(text=html)))
    results = instance.search({"type": "NAME", "value": "Maria"})

    urls = {row["raw_payload"]["url"] for row in results}
    assert "https://www.jusbrasil.com.br/jurisprudencia/12345" in urls
    assert "https://www.jusbrasil.com.br/processos/abc" in urls
    assert "https://other.example/path" not in urls


@pytest.mark.unit
def test_instagram_returns_existence_signal():
    _import_all_plugins()
    cls = get_plugin("instagram")
    instance = cls(http_client=_http_client(_make_response(200)))
    results = instance.search({"type": "NAME", "value": "maria.silva"})

    assert len(results) == 1
    assert results[0]["raw_payload"]["exists"] is True
    assert results[0]["raw_payload"]["username"] == "maria.silva"


@pytest.mark.unit
def test_instagram_rejects_invalid_username():
    _import_all_plugins()
    cls = get_plugin("instagram")
    instance = cls(http_client=_http_client(_make_response(200)))
    # Username with disallowed chars must be rejected before the HTTP call.
    assert instance.search({"type": "NAME", "value": "maria silva!"}) == []


@pytest.mark.unit
def test_instagram_email_extracts_local_part():
    _import_all_plugins()
    cls = get_plugin("instagram")
    instance = cls(http_client=_http_client(_make_response(200)))
    results = instance.search({"type": "EMAIL", "value": "maria@example.com"})
    assert len(results) == 1
    assert results[0]["raw_payload"]["username"] == "maria"


@pytest.mark.unit
def test_tiktok_only_returns_when_username_appears_in_body():
    _import_all_plugins()
    cls = get_plugin("tiktok")
    # Body contains the candidate → kept.
    body_with_user = "<html>profile mariasilva is here</html>"
    instance = cls(http_client=_http_client(_make_response(text=body_with_user)))
    results = instance.search({"type": "NAME", "value": "Maria Silva"})
    assert len(results) >= 1


@pytest.mark.unit
def test_facebook_extracts_only_facebook_urls():
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("facebook")
    html = """<html><body>
        <a class="result__a" href="https://www.facebook.com/maria.silva">Maria Silva</a>
        <a class="result__a" href="https://twitter.com/x">Off-domain</a>
    </body></html>"""
    instance = cls(http_client=_http_client(_make_response(text=html)))
    results = instance.search({"type": "NAME", "value": "Maria"})

    urls = {row["raw_payload"]["url"] for row in results}
    assert "https://www.facebook.com/maria.silva" in urls
    assert "https://twitter.com/x" not in urls


@pytest.mark.unit
def test_google_returns_empty_when_no_results():
    """#377: no demo fallback — an empty SERP (and no render path) yields no fake results."""
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("google")
    instance = cls(http_client=_http_client(_make_response(text="<html></html>")))
    results = instance.search({"type": "NAME", "value": "Maria"})
    assert results == []


@pytest.mark.unit
def test_linkedin_username_candidates_dedupe():
    _import_all_plugins()
    from workers.scrapers.linkedin_scraper import _username_candidates

    cands = _username_candidates("Maria da Silva")
    # Slug of full name + first-last variants. Length capped at 3.
    assert len(cands) <= 3
    assert all(c == c.lower() for c in cands)


@pytest.mark.unit
def test_kwai_username_candidates_dedupe():
    _import_all_plugins()
    from workers.scrapers.kwai_scraper import _username_candidates

    cands = _username_candidates("Maria Silva")
    assert len(cands) <= 3


@pytest.mark.unit
class TestBrowserFallback:
    """The four ``needs_browser=True`` plugins fall back to ``http_client.render``
    when the requests-path returns no usable hits. These tests pin that contract.
    """

    def test_google_uses_rendered_html_when_requests_path_empty(self):
        pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
        _import_all_plugins()
        cls = get_plugin("google")

        rendered = (
            "<html><body>"
            + ("<!--padding-->" * 1000)  # exceed _RENDERED_HTML_MIN_BYTES
            + '<div class="g"><h3>Rendered hit</h3>'
            '<a href="https://example.test/profile">link</a></div>'
            "</body></html>"
        )
        client = _http_client(_make_response(text="<html></html>"), render=rendered)
        results = cls(http_client=client).search({"type": "NAME", "value": "Maria"})

        urls = {r["raw_payload"]["url"] for r in results}
        assert "https://example.test/profile" in urls
        # The render path must have been invoked exactly once with the SERP URL.
        client.render.assert_called_once()
        assert "google.com/search" in client.render.call_args.args[0]

    def test_google_skips_render_when_html_path_already_returns_results(self):
        pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
        _import_all_plugins()
        cls = get_plugin("google")

        html = '<div class="g"><h3>Direct hit</h3><a href="https://example.test/x">link</a></div>'
        client = _http_client(_make_response(text=html), render="should-not-be-used")
        results = cls(http_client=client).search({"type": "NAME", "value": "Maria"})

        assert any(r["raw_payload"]["url"] == "https://example.test/x" for r in results)
        client.render.assert_not_called()

    def test_google_render_short_html_returns_empty(self):
        """Rendered HTML below the 10KB threshold = JS-only consent shell — drop, no demo (#377)."""
        pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
        _import_all_plugins()
        cls = get_plugin("google")
        client = _http_client(_make_response(text="<html></html>"), render="<html></html>")
        results = cls(http_client=client).search({"type": "NAME", "value": "Maria"})

        assert results == []

    def test_instagram_render_confirms_existence_when_requests_path_fails(self):
        _import_all_plugins()
        cls = get_plugin("instagram")
        rendered = '<html><body class="profilePage_xyz">profile</body></html>'
        client = _http_client(_make_response(404), render=rendered)
        results = cls(http_client=client).search({"type": "NAME", "value": "maria.silva"})

        assert len(results) == 1
        assert results[0]["raw_payload"]["exists"] is True
        client.render.assert_called_once()

    def test_instagram_render_returns_empty_on_not_found_marker(self):
        _import_all_plugins()
        cls = get_plugin("instagram")
        rendered = "<html><body>Sorry, this page isn't available.</body></html>"
        client = _http_client(_make_response(404), render=rendered)
        assert cls(http_client=client).search({"type": "NAME", "value": "maria.silva"}) == []

    def test_tiktok_render_fallback_confirms_username(self):
        _import_all_plugins()
        cls = get_plugin("tiktok")
        # requests-path: 200 but body lacks the username → first path returns False;
        # render path: rendered DOM contains the username.
        client = _http_client(
            _make_response(200, text="<html>generic shell</html>"),
            render="<html>profile mariasilva loaded</html>",
        )
        results = cls(http_client=client).search({"type": "NAME", "value": "Maria Silva"})

        assert len(results) >= 1
        assert any(r["raw_payload"]["username"] == "mariasilva" for r in results)

    def test_facebook_render_fallback_when_requests_returns_no_profiles(self):
        pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
        _import_all_plugins()
        cls = get_plugin("facebook")
        empty = _make_response(text="<html><body>no results</body></html>")
        rendered = (
            '<html><body><a class="result__a" href="https://www.facebook.com/maria.silva">Maria Silva</a></body></html>'
        )
        client = _http_client(empty, render=rendered)
        results = cls(http_client=client).search({"type": "NAME", "value": "Maria"})

        urls = {r["raw_payload"]["url"] for r in results}
        assert "https://www.facebook.com/maria.silva" in urls
        client.render.assert_called_once()

    def test_render_unavailable_does_not_crash(self):
        """Slim-image dev runs (no Playwright) must not break the four plugins."""
        pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
        _import_all_plugins()
        # No render kwarg → helper deletes the attribute → getattr resolves to None.
        google = get_plugin("google")(http_client=_http_client(_make_response(404)))
        # No demo fallback anymore (#377) → empty, not a crash.
        assert google.search({"type": "NAME", "value": "Maria"}) == []

        instagram = get_plugin("instagram")(http_client=_http_client(_make_response(404)))
        assert instagram.search({"type": "NAME", "value": "maria.silva"}) == []


@pytest.mark.unit
def test_wikipedia_real_result_includes_media():
    _import_all_plugins()
    cls = get_plugin("wikipedia")
    api_payload = json.dumps(
        {
            "query": {
                "search": [{"title": "Maria da Silva", "pageid": 1, "snippet": "Maria", "timestamp": ""}],
                "searchinfo": {"totalhits": 1},
            }
        }
    )
    instance = cls(http_client=_http_client(_make_response(text=api_payload)))
    results = instance.search({"type": "NAME", "value": "Maria", "search_id": 7})
    assert len(results) == 1
    assert len(results[0]["media"]) == 1
    assert results[0]["media"][0]["content_b64"]


@pytest.mark.unit
def test_instagram_result_includes_media():
    _import_all_plugins()
    cls = get_plugin("instagram")
    instance = cls(http_client=_http_client(_make_response(200)))
    results = instance.search({"type": "NAME", "value": "maria.silva"})
    assert len(results) == 1
    assert len(results[0]["media"]) == 1


@pytest.mark.unit
def test_tiktok_result_includes_media():
    _import_all_plugins()
    cls = get_plugin("tiktok")
    body = "<html>profile mariasilva is here</html>"
    instance = cls(http_client=_http_client(_make_response(text=body)))
    results = instance.search({"type": "NAME", "value": "Maria Silva"})
    assert len(results) >= 1
    assert all(len(r["media"]) == 1 for r in results)


@pytest.mark.unit
def test_facebook_result_includes_media():
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("facebook")
    html = """<html><body>
        <a class="result__a" href="https://www.facebook.com/maria.silva">Maria Silva</a>
    </body></html>"""
    instance = cls(http_client=_http_client(_make_response(text=html)))
    results = instance.search({"type": "NAME", "value": "Maria"})
    assert len(results) >= 1
    assert all(len(r["media"]) == 1 for r in results)


@pytest.mark.unit
def test_empty_intent_value_returns_empty_for_all():
    """Every migrated scraper must short-circuit on empty input."""
    _import_all_plugins()
    for name in (
        "wikipedia",
        "dou",
        "dodf",
        "jusbrasil",
        "linkedin",
        "kwai",
        "instagram",
        "tiktok",
        "facebook",
        "google",
    ):
        cls = get_plugin(name)
        instance = cls(http_client=_http_client(_make_response(200)))
        assert instance.search({"type": "NAME", "value": ""}) == []
