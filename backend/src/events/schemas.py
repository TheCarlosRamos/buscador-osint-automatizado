"""Schemas for Kafka event publishing."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class EventType(StrEnum):
    """Supported Kafka event types for search and dossier lifecycles."""

    DOSSIER_GENERATION_STARTED = "DOSSIER_GENERATION_STARTED"
    DOSSIER_GENERATION_PROGRESS = "DOSSIER_GENERATION_PROGRESS"
    DOSSIER_GENERATION_COMPLETED = "DOSSIER_GENERATION_COMPLETED"
    DOSSIER_GENERATION_FAILED = "DOSSIER_GENERATION_FAILED"
    SEARCH_STARTED = "SEARCH_STARTED"
    SEARCH_COMPLETED = "SEARCH_COMPLETED"
    SEARCH_FAILED = "SEARCH_FAILED"
    SCRAPER_STARTED = "SCRAPER_STARTED"
    SCRAPER_COMPLETED = "SCRAPER_COMPLETED"
    SCRAPER_FAILED = "SCRAPER_FAILED"
    ETL_STARTED = "ETL_STARTED"
    ETL_COMPLETED = "ETL_COMPLETED"
    ETL_FAILED = "ETL_FAILED"


class EventSchema(BaseModel):
    """Canonical event payload sent through Kafka."""

    model_config = ConfigDict(extra="forbid")

    event_type: EventType
    search_id: str
    dossier_id: str
    timestamp: datetime
    user_id: str
    details: dict[str, Any]


class DeadLetterEvent(BaseModel):
    """Envelope stored in Kafka when an event cannot be processed."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    source_topic: str
    error: str
    raw_event: dict[str, Any]
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
