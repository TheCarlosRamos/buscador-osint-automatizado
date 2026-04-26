"""Kafka publisher for domain events and dead-letter events."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Protocol

from src.core.config import KafkaSettings
from src.events.schemas import DeadLetterEvent


class KafkaPublishError(RuntimeError):
    """Raised when Kafka fails to acknowledge a published message."""


class KafkaProducerProtocol(Protocol):
    """Subset of the confluent-kafka Producer API used by this module."""

    def produce(self, topic: str, value: str, key: str | None = None, on_delivery: Any | None = None) -> None:
        """Publish a message to Kafka."""

    def flush(self, timeout: float | None = None) -> int:
        """Wait for pending messages to be delivered."""


def build_kafka_producer(settings: KafkaSettings) -> KafkaProducerProtocol:
    """Build the default Kafka producer."""
    from confluent_kafka import Producer

    return Producer(
        {
            "bootstrap.servers": settings.bootstrap_servers,
            "client.id": settings.client_id,
        }
    )


class KafkaEventPublisher:
    """Publish events to Kafka, including unprocessable-event dead letters."""

    def __init__(
        self,
        settings: KafkaSettings | None = None,
        producer: KafkaProducerProtocol | None = None,
        flush_timeout: float = 5.0,
    ) -> None:
        self._settings = settings or KafkaSettings()
        self._producer = producer or build_kafka_producer(self._settings)
        self._flush_timeout = flush_timeout
        self._delivery_errors: list[str] = []

    def publish_json(self, topic: str, payload: Mapping[str, Any], key: str | None = None) -> None:
        """Publish a JSON payload to Kafka."""
        self._delivery_errors.clear()
        self._producer.produce(
            topic,
            key=key,
            value=json.dumps(payload, default=str, separators=(",", ":")),
            on_delivery=self._record_delivery_result,
        )
        self._producer.flush(self._flush_timeout)
        if self._delivery_errors:
            raise KafkaPublishError("; ".join(self._delivery_errors))

    def capture_unprocessable_event(
        self,
        source_topic: str,
        raw_event: Mapping[str, Any],
        error: str,
        key: str | None = None,
    ) -> DeadLetterEvent:
        """Publish an unprocessable event to the configured dead-letter topic."""
        dead_letter = DeadLetterEvent(
            source_topic=source_topic,
            raw_event=dict(raw_event),
            error=error,
        )
        self.publish_json(
            self._settings.dead_letter_topic,
            dead_letter.model_dump(mode="json"),
            key=key or self._event_key(raw_event),
        )
        return dead_letter

    def _record_delivery_result(self, error: Any, message: Any) -> None:
        if error is not None:
            self._delivery_errors.append(str(error))

    def _event_key(self, event: Mapping[str, Any]) -> str | None:
        for field in ("search_id", "dossier_id", "user_id"):
            value = event.get(field)
            if value:
                return str(value)
        return None
