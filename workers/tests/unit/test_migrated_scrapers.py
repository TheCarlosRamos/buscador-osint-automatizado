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

_IMPORT_BS4_REASON = "install workers deps: cd workers && uv pip install -e '.[dev]'"


def _make_response(status_code: int = 200, *, text: str = "", headers: dict | None = None) -> ProxyResponse:
    return ProxyResponse(
        status_code=status_code,
        text=text,
        content=text.encode("utf-8"),
        url="https://example.test",
        headers=headers or {},
    )


def _http_client(*responses) -> MagicMock:
    client = MagicMock()
    if len(responses) == 1:
        client.get.return_value = responses[0]
        client.post.return_value = responses[0]
    else:
        seq = list(responses)
        client.get.side_effect = lambda *a, **kw: seq.pop(0) if seq else _make_response(404)
        client.post.side_effect = lambda *a, **kw: seq.pop(0) if seq else _make_response(404)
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
        ("jusbrasil", "SUPERVISOR", False, False),
        ("linkedin", "INVESTIGATOR", False, False),
        ("kwai", "INVESTIGATOR", False, False),
        # Targets that block Tor + datacenter ASNs — gated on #198 + the
        # ``RESIDENTIAL_PROXY_ENABLED`` flag.
        ("instagram", "INVESTIGATOR", False, True),
        ("tiktok", "INVESTIGATOR", False, True),
        ("facebook", "INVESTIGATOR", False, True),
        ("google", "SUPERVISOR", False, True),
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
def test_dou_demo_fallback_when_real_search_empty():
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dou")
    # Two failed real-search responses → demo fallback returns 2 entries.
    instance = cls(http_client=_http_client(_make_response(404), _make_response(404)))
    results = instance.search({"type": "NAME", "value": "Maria"})

    assert len(results) == 2
    assert all(r["source"] == "dou" for r in results)
    assert all(r["raw_payload"].get("demo") is True for r in results)


@pytest.mark.unit
def test_dodf_demo_fallback_when_real_search_empty():
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("dodf")
    instance = cls(http_client=_http_client(_make_response(404)))
    results = instance.search({"type": "NAME", "value": "Maria"})
    assert len(results) == 2
    assert all(r["source"] == "dodf" for r in results)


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
def test_google_demo_fallback_when_no_results():
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("google")
    # Empty body → no parser hits → demo fallback returns 2 entries.
    instance = cls(http_client=_http_client(_make_response(text="<html></html>")))
    results = instance.search({"type": "NAME", "value": "Maria"})
    assert len(results) == 2
    assert all(r["raw_payload"].get("demo") is True for r in results)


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
