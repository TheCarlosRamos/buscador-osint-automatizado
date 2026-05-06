"""Unit tests for :mod:`src.events.consumer` (issue #18 §3).

Pins the contract between Kafka, the in-memory fan-out, and the
dead-letter publisher. The poll thread is bypassed: tests feed messages
directly to ``KafkaEventConsumer.dispatch`` so behaviour is deterministic
and we never touch a real broker.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from src.events.consumer import KafkaEventConsumer


class _FakeMessage:
    """Stand-in for a confluent-kafka Message object."""

    def __init__(self, *, topic: str, value: bytes | None, error: Any | None = None) -> None:
        self._topic = topic
        self._value = value
        self._error = error

    def topic(self) -> str:
        return self._topic

    def value(self) -> bytes | None:
        return self._value

    def error(self) -> Any | None:
        return self._error


class _RecordingPublisher:
    """Captures dead-letter calls without touching Kafka."""

    def __init__(self) -> None:
        self.dead_letter_calls: list[dict[str, Any]] = []

    def capture_unprocessable_event(
        self,
        *,
        source_topic: str,
        raw_event: dict[str, Any],
        error: str,
        key: str | None = None,
    ) -> None:
        self.dead_letter_calls.append(
            {"source_topic": source_topic, "raw_event": raw_event, "error": error, "key": key}
        )


def _good_message(*, topic: str, search_id: str, event_type: str = "SEARCH_STARTED") -> _FakeMessage:
    payload = {
        "event_type": event_type,
        "search_id": search_id,
        "dossier_id": "0",
        "timestamp": "2026-05-03T00:00:00+00:00",
        "user_id": "1",
        "details": {},
    }
    return _FakeMessage(topic=topic, value=json.dumps(payload).encode("utf-8"))


@pytest.mark.unit
class TestDispatch:
    def test_routes_to_subscribers_for_matching_search_id(self):
        consumer = KafkaEventConsumer()
        queue = consumer.subscribe("42")
        consumer.dispatch(_good_message(topic="search.events", search_id="42"))
        assert queue.qsize() == 1
        payload = queue.get_nowait()
        assert payload["search_id"] == "42"
        assert payload["event_type"] == "SEARCH_STARTED"

    def test_skips_subscribers_for_other_search_ids(self):
        consumer = KafkaEventConsumer()
        queue_for_42 = consumer.subscribe("42")
        queue_for_99 = consumer.subscribe("99")
        consumer.dispatch(_good_message(topic="search.events", search_id="42"))
        assert queue_for_42.qsize() == 1
        assert queue_for_99.qsize() == 0

    def test_fans_out_to_multiple_subscribers_of_same_search(self):
        consumer = KafkaEventConsumer()
        q1 = consumer.subscribe("42")
        q2 = consumer.subscribe("42")
        consumer.dispatch(_good_message(topic="search.events", search_id="42"))
        assert q1.qsize() == 1
        assert q2.qsize() == 1

    def test_unsubscribe_removes_queue_from_fan_out(self):
        consumer = KafkaEventConsumer()
        queue = consumer.subscribe("42")
        consumer.unsubscribe("42", queue)
        consumer.dispatch(_good_message(topic="search.events", search_id="42"))
        assert queue.qsize() == 0

    def test_unsubscribe_is_idempotent(self):
        consumer = KafkaEventConsumer()
        queue = consumer.subscribe("42")
        consumer.unsubscribe("42", queue)
        # Second call must not raise even though the queue is already gone.
        consumer.unsubscribe("42", queue)


@pytest.mark.unit
class TestDeadLetter:
    def test_unparseable_message_routes_to_dead_letter(self):
        publisher = _RecordingPublisher()
        consumer = KafkaEventConsumer(publisher=publisher)  # type: ignore[arg-type]
        consumer.subscribe("42")  # subscribers exist; bad bytes still go to DLQ

        bad = _FakeMessage(topic="search.events", value=b"not json at all")
        consumer.dispatch(bad)

        assert len(publisher.dead_letter_calls) == 1
        call = publisher.dead_letter_calls[0]
        assert call["source_topic"] == "search.events"
        assert "json decode failed" in call["error"]

    def test_dlq_publish_failure_does_not_crash_dispatch(self, monkeypatch: pytest.MonkeyPatch):
        class _BrokenPublisher:
            def capture_unprocessable_event(self, **_kwargs: Any) -> None:
                raise RuntimeError("DLQ broker down")

        consumer = KafkaEventConsumer(publisher=_BrokenPublisher())  # type: ignore[arg-type]
        consumer.dispatch(_FakeMessage(topic="search.events", value=b"\xff\xff"))
        # No exception bubbled out — the loop must keep going even when
        # the DLQ itself is broken.

    def test_message_with_kafka_error_skipped_silently(self):
        consumer = KafkaEventConsumer()
        queue = consumer.subscribe("42")
        broken = _FakeMessage(topic="search.events", value=None, error="broker disconnected")
        consumer.dispatch(broken)
        assert queue.qsize() == 0


@pytest.mark.unit
class TestSlowConsumer:
    def test_full_queue_drops_oldest(self):
        consumer = KafkaEventConsumer(queue_maxsize=2)
        queue = consumer.subscribe("42")

        for i in range(3):
            consumer.dispatch(_good_message(topic="search.events", search_id="42", event_type=f"E{i}"))

        # Queue capped at 2; the oldest event is dropped to make room
        # for the newest. This protects fan-out from a laggy consumer.
        assert queue.qsize() == 2
        first = queue.get_nowait()
        second = queue.get_nowait()
        # Newest two messages survive; the very first one was evicted.
        assert {first["event_type"], second["event_type"]} == {"E1", "E2"}


@pytest.mark.unit
class TestSearchIdExtraction:
    def test_payload_without_search_id_is_dropped(self):
        consumer = KafkaEventConsumer()
        queue = consumer.subscribe("42")
        msg = _FakeMessage(
            topic="search.events",
            value=json.dumps({"event_type": "X", "dossier_id": "1"}).encode("utf-8"),
        )
        consumer.dispatch(msg)
        assert queue.qsize() == 0

    def test_non_dict_payload_dropped(self):
        consumer = KafkaEventConsumer()
        consumer.subscribe("42")
        msg = _FakeMessage(topic="search.events", value=json.dumps([1, 2, 3]).encode("utf-8"))
        consumer.dispatch(msg)  # Must not raise.


@pytest.mark.unit
class TestLoopBridge:
    def test_dispatch_with_loop_uses_call_soon_threadsafe(self):
        """When ``_loop`` is set, dispatch must hand work to the loop —
        not write directly to the queue. We pin this by giving the
        consumer a fake loop and asserting it received the call."""
        loop_calls: list[tuple] = []

        class _FakeLoop:
            def call_soon_threadsafe(self, callback, *args):
                loop_calls.append((callback, args))

        consumer = KafkaEventConsumer()
        queue = consumer.subscribe("42")
        consumer._loop = _FakeLoop()  # type: ignore[assignment]

        consumer.dispatch(_good_message(topic="search.events", search_id="42"))
        # Loop got exactly one scheduling call; queue is still empty
        # because the fake loop didn't actually run the callback.
        assert len(loop_calls) == 1
        assert queue.qsize() == 0


@pytest.mark.unit
class TestStartStopWithoutBroker:
    def test_start_without_broker_does_not_raise(self, monkeypatch: pytest.MonkeyPatch):
        """When confluent_kafka import or connection fails, the consumer
        must still start in degraded mode (poll loop runs, no events flow)."""
        from src.events import consumer as consumer_module

        def boom(_settings: object) -> object:
            raise RuntimeError("broker unreachable")

        monkeypatch.setattr(consumer_module, "build_kafka_consumer", boom)

        loop = asyncio.new_event_loop()
        try:
            consumer = KafkaEventConsumer()
            consumer.start(loop)
            # Started successfully even though the broker rejected us.
            assert consumer._consumer is None
            consumer.stop(timeout=1.0)
        finally:
            loop.close()
