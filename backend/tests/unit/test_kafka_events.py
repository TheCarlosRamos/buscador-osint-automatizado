"""Tests for Kafka event publishing."""

import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from src.core.config import KafkaSettings
from src.events.kafka import KafkaEventPublisher, KafkaPublishError
from src.events.schemas import EventSchema


class FakeProducer:
    def __init__(self, delivery_error: str | None = None) -> None:
        self.delivery_error = delivery_error
        self.messages: list[dict[str, str | None]] = []
        self.flush_calls: list[float | None] = []

    def produce(self, topic, value, key=None, on_delivery=None):
        self.messages.append({"topic": topic, "value": value, "key": key})
        if on_delivery is not None:
            on_delivery(self.delivery_error, object())

    def flush(self, timeout=None):
        self.flush_calls.append(timeout)
        return 0


@pytest.mark.unit
class TestEventSchema:
    def test_event_schema_uses_required_contract(self):
        timestamp = datetime.now(UTC)
        event = EventSchema(
            event_type="dossier.completed",
            search_id="search-123",
            dossier_id="dossier-456",
            timestamp=timestamp,
            user_id="user-789",
            details={"status": "completed"},
        )

        assert event.model_dump() == {
            "event_type": "dossier.completed",
            "search_id": "search-123",
            "dossier_id": "dossier-456",
            "timestamp": timestamp,
            "user_id": "user-789",
            "details": {"status": "completed"},
        }

    def test_event_schema_rejects_missing_details(self):
        with pytest.raises(ValidationError):
            EventSchema(
                event_type="dossier.completed",
                search_id="search-123",
                dossier_id="dossier-456",
                timestamp=datetime.now(UTC),
                user_id="user-789",
            )

    def test_event_schema_rejects_extra_fields(self):
        with pytest.raises(ValidationError):
            EventSchema(
                event_type="dossier.completed",
                search_id="search-123",
                dossier_id="dossier-456",
                timestamp=datetime.now(UTC),
                user_id="user-789",
                details={},
                payload={},
            )


@pytest.mark.unit
class TestKafkaEventPublisher:
    def test_capture_unprocessable_event_publishes_to_dead_letter_topic(self):
        producer = FakeProducer()
        settings = KafkaSettings(dead_letter_topic="custom.dead-letter")
        publisher = KafkaEventPublisher(settings=settings, producer=producer)

        dead_letter = publisher.capture_unprocessable_event(
            source_topic=settings.dossier_events_topic,
            raw_event={
                "event_type": "dossier.completed",
                "search_id": "search-123",
                "dossier_id": "dossier-456",
                "timestamp": "2026-04-22T18:01:29Z",
                "user_id": "user-789",
                "details": {"status": "completed"},
            },
            error="consumer validation failed",
        )

        assert dead_letter.source_topic == "dossier.events"
        assert dead_letter.error == "consumer validation failed"
        assert len(producer.messages) == 1
        message = producer.messages[0]
        assert message["topic"] == "custom.dead-letter"
        assert message["key"] == "search-123"

        payload = json.loads(message["value"])
        assert payload["id"] == dead_letter.id
        assert payload["source_topic"] == "dossier.events"
        assert payload["error"] == "consumer validation failed"
        assert payload["raw_event"]["search_id"] == "search-123"
        assert "timestamp" in payload

    def test_capture_unprocessable_event_uses_dossier_id_as_fallback_key(self):
        producer = FakeProducer()
        publisher = KafkaEventPublisher(settings=KafkaSettings(), producer=producer)

        publisher.capture_unprocessable_event(
            source_topic="dossier.events",
            raw_event={"dossier_id": "dossier-456"},
            error="invalid event",
        )

        assert producer.messages[0]["key"] == "dossier-456"

    def test_publish_json_raises_when_delivery_fails(self):
        producer = FakeProducer(delivery_error="broker unavailable")
        publisher = KafkaEventPublisher(settings=KafkaSettings(), producer=producer)

        with pytest.raises(KafkaPublishError, match="broker unavailable"):
            publisher.publish_json("events.dead-letter", {"event": "invalid"})
