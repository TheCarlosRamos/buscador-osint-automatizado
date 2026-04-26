"""Schemas for Kafka event publishing."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class EventSchema(BaseModel):
    """Canonical event payload sent through Kafka."""

    model_config = ConfigDict(extra="forbid")

    event_type: str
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
