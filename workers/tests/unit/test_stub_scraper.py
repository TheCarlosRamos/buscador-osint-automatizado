"""Unit tests for StubScraper — issue #23 acceptance: end-to-end without network."""

from __future__ import annotations

import pytest

from workers.scrapers.stub_scraper import StubScraper
from workers.shared.registry import get_plugin


@pytest.mark.unit
def test_stub_registers_under_name_stub():
    # Decorator side-effect: importing the module fires ``@scraper_plugin``
    # which inserts "stub" into the registry. The autouse conftest fixture
    # cleared both the registry and the cached ``workers.scrapers.*`` modules,
    # so the import below re-executes the module body.
    import workers.scrapers.stub_scraper as stub_mod

    assert get_plugin("stub") is stub_mod.StubScraper


@pytest.mark.unit
def test_search_returns_one_synthetic_result():
    scraper = StubScraper()
    results = scraper.search({"type": "NAME", "value": "Maria Silva", "search_id": 42})

    assert len(results) == 1
    row = results[0]
    assert row["source"] == "stub"
    assert row["search_id"] == 42
    assert row["raw_payload"]["stub"] is True
    assert "scraped_at" in row
    assert row["source_url"].startswith("https://stub.invalid/")


@pytest.mark.unit
def test_search_does_not_call_http_client():
    """The stub must work without a configured http_client (network-free)."""
    scraper = StubScraper(http_client=None)
    results = scraper.search({"type": "NAME", "value": "x"})
    assert results  # produces output despite http_client being None


@pytest.mark.unit
def test_search_includes_synthetic_media():
    import base64

    scraper = StubScraper()
    results = scraper.search({"type": "NAME", "value": "Maria Silva", "search_id": 1})
    assert len(results) == 1
    media = results[0]["media"]
    assert len(media) == 1
    assert media[0]["filename"] == "stub.html"
    assert media[0]["content_type"] == "text/html"
    content = base64.b64decode(media[0]["content_b64"])
    assert b"Maria Silva" in content
