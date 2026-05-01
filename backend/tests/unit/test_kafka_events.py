"""Tests for Kafka event publishing."""

import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from src.core.config import KafkaSettings
from src.events.kafka import KafkaEventPublisher, KafkaPublishError
from src.events.schemas import EventSchema, EventType


class _FakeTopicMetadata:
    def __init__(self, error: object | None = None) -> None:
        self.error = error


class _FakeClusterMetadata:
    def __init__(self, topics: dict[str, _FakeTopicMetadata]) -> None:
        self.topics = topics


class FakeProducer:
    def __init__(
        self,
        delivery_error: str | None = None,
        topics: dict[str, _FakeTopicMetadata] | None = None,
    ) -> None:
        self.delivery_error = delivery_error
        self.messages: list[dict[str, str | None]] = []
        self.flush_calls: list[float | None] = []
        self.list_topics_calls: list[float] = []
        self._topics = topics if topics is not None else {}

    def produce(self, topic, value, key=None, on_delivery=None):
        self.messages.append({"topic": topic, "value": value, "key": key})
        if on_delivery is not None:
            on_delivery(self.delivery_error, object())

    def flush(self, timeout=None):
        self.flush_calls.append(timeout)
        return 0

    def list_topics(self, timeout: float = -1.0) -> _FakeClusterMetadata:
        self.list_topics_calls.append(timeout)
        return _FakeClusterMetadata(self._topics)


def _all_topics(settings: KafkaSettings) -> dict[str, _FakeTopicMetadata]:
    return {
        settings.dossier_events_topic: _FakeTopicMetadata(),
        settings.search_events_topic: _FakeTopicMetadata(),
        settings.system_alerts_topic: _FakeTopicMetadata(),
        settings.dead_letter_topic: _FakeTopicMetadata(),
    }


@pytest.mark.unit
class TestEventSchema:
    def test_event_type_defines_dossier_lifecycle_events(self):
        assert EventType.DOSSIER_GENERATION_STARTED == "DOSSIER_GENERATION_STARTED"
        assert EventType.DOSSIER_GENERATION_PROGRESS == "DOSSIER_GENERATION_PROGRESS"
        assert EventType.DOSSIER_GENERATION_COMPLETED == "DOSSIER_GENERATION_COMPLETED"
        assert EventType.DOSSIER_GENERATION_FAILED == "DOSSIER_GENERATION_FAILED"

    def test_event_type_defines_search_lifecycle_events(self):
        assert EventType.SEARCH_STARTED == "SEARCH_STARTED"
        assert EventType.SCRAPER_COMPLETED == "SCRAPER_COMPLETED"
        assert EventType.SEARCH_COMPLETED == "SEARCH_COMPLETED"
        assert EventType.SEARCH_FAILED == "SEARCH_FAILED"

    def test_event_schema_uses_required_contract(self):
        timestamp = datetime.now(UTC)
        event = EventSchema(
            event_type=EventType.DOSSIER_GENERATION_COMPLETED,
            search_id="search-123",
            dossier_id="dossier-456",
            timestamp=timestamp,
            user_id="user-789",
            details={"status": "completed"},
        )

        assert event.model_dump() == {
            "event_type": EventType.DOSSIER_GENERATION_COMPLETED,
            "search_id": "search-123",
            "dossier_id": "dossier-456",
            "timestamp": timestamp,
            "user_id": "user-789",
            "details": {"status": "completed"},
        }

    def test_event_schema_rejects_missing_details(self):
        with pytest.raises(ValidationError):
            EventSchema(
                event_type=EventType.DOSSIER_GENERATION_COMPLETED,
                search_id="search-123",
                dossier_id="dossier-456",
                timestamp=datetime.now(UTC),
                user_id="user-789",
            )

    def test_event_schema_rejects_extra_fields(self):
        with pytest.raises(ValidationError):
            EventSchema(
                event_type=EventType.DOSSIER_GENERATION_COMPLETED,
                search_id="search-123",
                dossier_id="dossier-456",
                timestamp=datetime.now(UTC),
                user_id="user-789",
                details={},
                payload={},
            )

    def test_event_schema_rejects_unknown_event_type(self):
        with pytest.raises(ValidationError):
            EventSchema(
                event_type="DOSSIER_UNKNOWN",
                search_id="search-123",
                dossier_id="dossier-456",
                timestamp=datetime.now(UTC),
                user_id="user-789",
                details={},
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
                "event_type": EventType.DOSSIER_GENERATION_COMPLETED,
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

    def test_publish_json_does_not_keep_delivery_state_on_publisher(self):
        # Per the race-condition fix, _delivery_errors must be a closure local,
        # never an instance attribute shared across concurrent calls.
        producer = FakeProducer()
        publisher = KafkaEventPublisher(settings=KafkaSettings(), producer=producer)

        publisher.publish_json("dossier.events", {"event": "ok"})

        assert not hasattr(publisher, "_delivery_errors")


@pytest.mark.unit
class TestKafkaEventPublisherHealthCheck:
    def test_health_check_ok_when_all_required_topics_present(self):
        settings = KafkaSettings()
        producer = FakeProducer(topics=_all_topics(settings))
        publisher = KafkaEventPublisher(settings=settings, producer=producer)

        result = publisher.health_check(timeout=2.0)

        assert result == {"status": "ok"}
        assert producer.list_topics_calls == [2.0]

    def test_health_check_reports_missing_topics(self):
        settings = KafkaSettings()
        topics = _all_topics(settings)
        del topics[settings.dead_letter_topic]
        publisher = KafkaEventPublisher(settings=settings, producer=FakeProducer(topics=topics))

        result = publisher.health_check()

        assert result["status"] == "error"
        assert "missing topics" in result["detail"]
        assert settings.dead_letter_topic in result["detail"]

    def test_health_check_reports_inactive_topics(self):
        settings = KafkaSettings()
        topics = _all_topics(settings)
        topics[settings.search_events_topic] = _FakeTopicMetadata(error="LEADER_NOT_AVAILABLE")
        publisher = KafkaEventPublisher(settings=settings, producer=FakeProducer(topics=topics))

        result = publisher.health_check()

        assert result["status"] == "error"
        assert "inactive topics" in result["detail"]
        assert "LEADER_NOT_AVAILABLE" in result["detail"]

    def test_health_check_reuses_the_same_producer_across_calls(self):
        settings = KafkaSettings()
        producer = FakeProducer(topics=_all_topics(settings))
        publisher = KafkaEventPublisher(settings=settings, producer=producer)

        for _ in range(5):
            publisher.health_check()

        assert len(producer.list_topics_calls) == 5
