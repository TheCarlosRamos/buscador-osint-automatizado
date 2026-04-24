"""Pydantic schemas — contract between crawlers and the ETL pipeline."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ScrapedMedia(BaseModel):
    """A binary artifact (screenshot, download) produced by a scraper.

    Bytes are base64-encoded because Celery's serializer is JSON-only
    (see backend/src/core/celery_app.py).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    filename: str
    content_type: str
    content_b64: str


class ScraperResult(BaseModel):
    """Canonical input to the ETL pipeline.

    Every crawler must produce this shape. Enforced immutable + no extra
    fields so contract drift surfaces as a validation error at the
    `extract` stage, never silently downstream.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    search_id: int = Field(..., gt=0)
    inquiry_id: int | None = None
    source: str = Field(..., min_length=1, max_length=64)
    source_url: str = Field(..., min_length=1)
    scraped_at: datetime
    raw_payload: dict[str, Any] = Field(default_factory=dict)
    media: list[ScrapedMedia] = Field(default_factory=list)
