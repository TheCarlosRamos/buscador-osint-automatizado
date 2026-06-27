"""Unit tests for LinkedIn relevance scoring — issue #314."""

from __future__ import annotations

import json

import pytest

from workers.scrapers.linkedin_scraper import (
    MIN_NAME_SCORE,
    MIN_RELEVANCE_SCORE,
    compute_relevance_score,
)
from workers.shared.registry import get_plugin
from workers.tests.unit.test_migrated_scrapers import (
    _http_client,
    _import_all_plugins,
    _make_response,
)

_IMPORT_BS4_REASON = "install workers deps: cd workers && uv pip install -e '.[dev]'"


def _linkedin_person_html(
    *,
    name: str,
    job_title: str = "Analista",
    employer: str = "Empresa X",
    locality: str = "Brasilia",
    region: str = "DF",
) -> str:
    payload = {
        "@context": "https://schema.org",
        "@type": "Person",
        "name": name,
        "jobTitle": job_title,
        "worksFor": {"@type": "Organization", "name": employer},
        "address": {
            "@type": "PostalAddress",
            "addressLocality": locality,
            "addressRegion": region,
        },
    }
    return f'<html><head><script type="application/ld+json">{json.dumps(payload)}</script></head><body></body></html>'


@pytest.mark.unit
def test_compute_relevance_score_exact_name():
    score, components = compute_relevance_score(
        query_name="Maria da Silva",
        query_location=None,
        query_employer=None,
        profile_name="Maria da Silva",
        profile_location="",
        profile_employer="",
        profile_headline="",
    )
    assert score == 1.0
    assert components["name"] == 1.0


@pytest.mark.unit
def test_compute_relevance_score_rejects_similar_wrong_name():
    score, components = compute_relevance_score(
        query_name="Maria da Silva",
        query_location=None,
        query_employer=None,
        profile_name="Mariana Silvestre",
        profile_location="",
        profile_employer="",
        profile_headline="",
    )
    assert score < MIN_NAME_SCORE
    assert components["name"] < MIN_NAME_SCORE


@pytest.mark.unit
def test_compute_relevance_score_multidimensional():
    score, components = compute_relevance_score(
        query_name="Maria da Silva",
        query_location="Brasilia",
        query_employer="Empresa X",
        profile_name="Maria da Silva",
        profile_location="Brasilia, DF",
        profile_employer="Empresa X",
        profile_headline="Analista na Empresa X",
    )
    assert score >= MIN_RELEVANCE_SCORE
    assert 0.0 <= score <= 1.0
    assert set(components) == {"name", "location", "employer"}


@pytest.mark.unit
def test_compute_relevance_score_bounded_to_unit_interval():
    score, _components = compute_relevance_score(
        query_name="Joao",
        query_location="Sao Paulo",
        query_employer="Petrobras",
        profile_name="Joao Pedro Costa",
        profile_location="Rio de Janeiro",
        profile_employer="Outra Empresa",
        profile_headline="Engenheiro",
    )
    assert 0.0 <= score <= 1.0


@pytest.mark.unit
def test_linkedin_search_keeps_high_score_profile():
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("linkedin")
    html = _linkedin_person_html(name="Maria da Silva")
    instance = cls(http_client=_http_client(_make_response(text=html)))
    results = instance.search({"type": "NAME", "value": "Maria da Silva", "search_id": 1})

    assert len(results) >= 1
    row = results[0]
    assert row["raw_payload"]["relevance_score"] >= MIN_RELEVANCE_SCORE
    assert row["raw_payload"]["location"] == "Brasilia, DF"
    assert row["raw_payload"]["employer"] == "Empresa X"


@pytest.mark.unit
def test_linkedin_search_rejects_low_score_profile():
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("linkedin")
    html = _linkedin_person_html(name="Mariana Silvestre", employer="Outra Empresa", locality="Curitiba")
    instance = cls(http_client=_http_client(_make_response(text=html)))
    results = instance.search(
        {
            "type": "NAME",
            "value": "Maria da Silva",
            "location": "Brasilia",
            "employer": "Empresa X",
            "search_id": 1,
        },
    )

    assert results == []


@pytest.mark.unit
def test_linkedin_result_includes_media():
    pytest.importorskip("bs4", reason=_IMPORT_BS4_REASON)
    _import_all_plugins()
    cls = get_plugin("linkedin")
    html = _linkedin_person_html(name="Maria da Silva")
    instance = cls(http_client=_http_client(_make_response(text=html)))
    results = instance.search({"type": "NAME", "value": "Maria da Silva", "search_id": 1})

    assert len(results) >= 1
    assert all(len(r["media"]) == 1 for r in results)
