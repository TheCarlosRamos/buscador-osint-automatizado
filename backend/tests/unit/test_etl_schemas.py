"""Unit tests for the ScraperResult / ScrapedMedia contract."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from src.etl.schemas import ScrapedMedia, ScraperResult


def _base_kwargs() -> dict:
    return {
        "search_id": 1,
        "inquiry_id": 42,
        "source": "facebook",
        "source_url": "https://example.test/profile/1",
        "scraped_at": datetime.now(UTC),
        "raw_payload": {"name": "Fulano"},
    }


def test_valid_scraper_result_accepts_minimal_shape() -> None:
    result = ScraperResult(**_base_kwargs())
    assert result.search_id == 1
    assert result.media == []


def test_scraper_result_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ScraperResult(**_base_kwargs(), unknown="x")


def test_scraper_result_rejects_missing_source() -> None:
    kwargs = _base_kwargs()
    del kwargs["source"]
    with pytest.raises(ValidationError):
        ScraperResult(**kwargs)


def test_scraper_result_rejects_non_positive_search_id() -> None:
    kwargs = _base_kwargs() | {"search_id": 0}
    with pytest.raises(ValidationError):
        ScraperResult(**kwargs)


def test_scraper_result_is_frozen() -> None:
    result = ScraperResult(**_base_kwargs())
    with pytest.raises(ValidationError):
        result.search_id = 999


def test_scraped_media_requires_all_fields() -> None:
    with pytest.raises(ValidationError):
        ScrapedMedia(filename="a.png", content_type="image/png")
