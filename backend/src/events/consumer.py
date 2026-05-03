"""Kafka consumer + per-search async fan-out — issue #18 §3.

Bridges the synchronous ``confluent-kafka`` Consumer API to the asyncio
world the FastAPI SSE endpoint lives in. One background thread polls
Kafka; for each event the consumer looks up subscribers keyed by
``search_id`` and pushes the payload onto each subscriber's
``asyncio.Queue`` via ``loop.call_soon_threadsafe``. The endpoint awaits
``queue.get()`` and forwards the event to the SSE client.

Failure modes:

- Unparseable JSON → :func:`KafkaEventPublisher.capture_unprocessable_event`
  routes it to the dead-letter topic. The poll loop keeps going.
- A subscriber's queue is full (slow consumer) → drop the oldest event so
  the new one lands. Better than blocking the entire fan-out for one
  laggy client.
- Kafka unreachable at startup → the consumer is created but the poll
  loop logs and continues; subscriptions are still served (they just
  produce no events). Tests pin this behaviour.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections import defaultdict
from collections.abc import Iterable
from typing import Any, Protocol

import structlog

from src.core.config import KafkaSettings
from src.events.kafka import KafkaEventPublisher

logger = structlog.get_logger(__name__)


class _MessageProtocol(Protocol):
    def topic(self) -> str: ...
    def value(self) -> bytes | None: ...
    def error(self) -> Any | None: ...


class ConsumerProtocol(Protocol):
    """Subset of the confluent-kafka Consumer API used by this module."""

    def subscribe(self, topics: list[str]) -> None: ...
    def poll(self, timeout: float) -> _MessageProtocol | None: ...
    def close(self) -> None: ...


def build_kafka_consumer(settings: KafkaSettings) -> ConsumerProtocol:
    """Build the default Kafka consumer.

    Imported lazily so unit tests that monkeypatch the consumer don't pay
    the librdkafka import cost.
    """
    from confluent_kafka import Consumer  # noqa: PLC0415

    return Consumer(
        {
            "bootstrap.servers": settings.bootstrap_servers,
            "client.id": f"{settings.client_id}-consumer",
            "group.id": f"{settings.client_id}-sse",
            "auto.offset.reset": "latest",
            "enable.auto.commit": True,
        }
    )


class KafkaEventConsumer:
    """Thread-backed Kafka consumer with per-search asyncio.Queue fan-out."""

    _SUBSCRIBE_TOPICS_KEYS: tuple[str, ...] = (
        "dossier_events_topic",
        "search_events_topic",
    )

    def __init__(
        self,
        *,
        settings: KafkaSettings | None = None,
        publisher: KafkaEventPublisher | None = None,
        consumer: ConsumerProtocol | None = None,
        poll_timeout: float = 1.0,
        queue_maxsize: int = 100,
    ) -> None:
        self._settings = settings or KafkaSettings()
        self._publisher = publisher
        self._consumer = consumer
        self._poll_timeout = poll_timeout
        self._queue_maxsize = queue_maxsize
        self._subscribers: dict[str, list[asyncio.Queue]] = defaultdict(list)
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        """Start polling Kafka in a daemon thread.

        The ``loop`` argument is captured so the polling thread can post
        events back into asyncio land via ``call_soon_threadsafe``.
        """
        if self._thread is not None:
            return
        if self._consumer is None:
            try:
                self._consumer = build_kafka_consumer(self._settings)
                self._consumer.subscribe(list(self._topics()))
            except Exception as exc:  # noqa: BLE001
                logger.warning("kafka_consumer_init_failed", error=str(exc))
                self._consumer = None

        self._loop = loop
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._poll_loop,
            daemon=True,
            name="kafka-event-consumer",
        )
        self._thread.start()

    def stop(self, *, timeout: float = 5.0) -> None:
        """Signal the poll loop to stop and join the thread."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
        if self._consumer is not None and hasattr(self._consumer, "close"):
            try:
                self._consumer.close()
            except Exception as exc:  # noqa: BLE001
                logger.warning("kafka_consumer_close_failed", error=str(exc))

    def subscribe(self, search_id: str) -> asyncio.Queue:
        """Register a subscriber for ``search_id`` and return its queue."""
        queue: asyncio.Queue = asyncio.Queue(maxsize=self._queue_maxsize)
        with self._lock:
            self._subscribers[search_id].append(queue)
        return queue

    def unsubscribe(self, search_id: str, queue: asyncio.Queue) -> None:
        """Remove a subscriber. Idempotent."""
        with self._lock:
            queues = self._subscribers.get(search_id)
            if queues is None:
                return
            try:
                queues.remove(queue)
            except ValueError:
                pass
            if not queues:
                del self._subscribers[search_id]

    def dispatch(self, message: _MessageProtocol) -> None:
        """Public entrypoint for a single message — exposed so tests can
        feed messages without spinning up the polling thread."""
        if message.error() is not None:
            logger.warning("kafka_consumer_message_error", error=str(message.error()))
            return
        raw = message.value()
        topic = message.topic()
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("kafka_consumer_unparseable", topic=topic, error=str(exc))
            if self._publisher is not None:
                try:
                    self._publisher.capture_unprocessable_event(
                        source_topic=topic,
                        raw_event={"raw_value": str(raw)[:1024]},
                        error=f"json decode failed: {exc}",
                    )
                except Exception as publish_exc:  # noqa: BLE001
                    logger.error("kafka_consumer_dlq_failed", error=str(publish_exc))
            return

        search_id = self._extract_search_id(payload)
        if search_id is None:
            return

        with self._lock:
            queues = list(self._subscribers.get(search_id, []))

        if not queues:
            return

        loop = self._loop
        for queue in queues:
            if loop is None:
                # Tests dispatch synchronously without a running loop.
                self._safe_put(queue, payload)
            else:
                loop.call_soon_threadsafe(self._safe_put, queue, payload)

    def _topics(self) -> Iterable[str]:
        for key in self._SUBSCRIBE_TOPICS_KEYS:
            yield getattr(self._settings, key)

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._consumer is None:
                # Degraded mode: no broker. Sleep and re-check the stop flag.
                self._stop_event.wait(timeout=self._poll_timeout)
                continue
            try:
                message = self._consumer.poll(timeout=self._poll_timeout)
            except Exception as exc:  # noqa: BLE001
                logger.warning("kafka_consumer_poll_failed", error=str(exc))
                self._stop_event.wait(timeout=self._poll_timeout)
                continue
            if message is None:
                continue
            try:
                self.dispatch(message)
            except Exception as exc:  # noqa: BLE001
                # Last-ditch guard so a buggy dispatch doesn't kill the
                # poll loop entirely. Log and continue.
                logger.error("kafka_consumer_dispatch_failed", error=str(exc))

    @staticmethod
    def _extract_search_id(payload: Any) -> str | None:
        if not isinstance(payload, dict):
            return None
        value = payload.get("search_id")
        if value is None:
            return None
        return str(value)

    def _safe_put(self, queue: asyncio.Queue, payload: dict[str, Any]) -> None:
        try:
            queue.put_nowait(payload)
            return
        except asyncio.QueueFull:
            pass
        # Slow consumer — drop the oldest to make room for the newest so
        # we don't block the fan-out on a single laggy client.
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            return
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:
            return
