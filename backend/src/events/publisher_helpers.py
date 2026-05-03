"""Service-layer helper for publishing canonical Kafka events — issue #18.

Centralises the topic-routing + payload-building so the half-dozen
service / Celery call sites that emit events don't have to duplicate
the same logic. Two contracts:

- A ``None`` publisher is a no-op. Services that accept an optional
  publisher parameter can pass through whatever the caller gave them
  without conditionally branching: the helper does that internally.
  Lets tests run without a real Kafka, and lets the orchestrator
  (#21) decide per-call whether to publish.
- Publish failures are swallowed and logged at WARNING. A flaky broker
  must not break the surrounding business operation — the audit log is
  still the source of truth, the SSE stream is opportunistic.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import structlog

from src.core.config import KafkaSettings
from src.events.kafka import KafkaEventPublisher
from src.events.schemas import EventSchema, EventType

logger = structlog.get_logger(__name__)


# Prefix → settings-attribute mapping. The schema enum already groups
# events by lifecycle (DOSSIER_*, SEARCH_*, SCRAPER_*, ETL_*); we route
# them to the matching topic so consumers can subscribe selectively.
_TOPIC_BY_PREFIX: tuple[tuple[str, str], ...] = (
    ("DOSSIER_", "dossier_events_topic"),
    ("SEARCH_", "search_events_topic"),
    ("SCRAPER_", "search_events_topic"),  # scraper events ride the search lifecycle topic
    ("ETL_", "search_events_topic"),  # ETL events likewise — they belong to a search
)


def _resolve_topic(event_type: EventType, settings: KafkaSettings) -> str:
    name = event_type.value
    for prefix, attr in _TOPIC_BY_PREFIX:
        if name.startswith(prefix):
            return getattr(settings, attr)
    # Fallback to the generic system topic so an event never gets dropped
    # silently when a new prefix is introduced ahead of this map.
    return settings.system_alerts_topic


def publish_event(
    publisher: KafkaEventPublisher | None,
    *,
    event_type: EventType,
    search_id: int | str,
    dossier_id: int | str | None = None,
    user_id: int | str | None = None,
    details: dict[str, Any] | None = None,
    settings: KafkaSettings | None = None,
) -> None:
    """Publish a canonical event payload to the right topic.

    No-op when ``publisher`` is ``None`` — services that accept an
    optional publisher don't need to gate their calls.
    """
    if publisher is None:
        return

    settings = settings or KafkaSettings()
    payload = EventSchema(
        event_type=event_type,
        search_id=str(search_id),
        # ``EventSchema`` requires ``dossier_id`` (it's a NOT NULL field
        # in the canonical schema). Use "0" as the sentinel for events
        # that don't have a dossier yet — the SSE consumer treats it
        # exactly like a missing field.
        dossier_id=str(dossier_id) if dossier_id is not None else "0",
        timestamp=datetime.now(UTC),
        user_id=str(user_id) if user_id is not None else "0",
        details=details or {},
    )
    topic = _resolve_topic(event_type, settings)

    try:
        publisher.publish_json(
            topic,
            payload.model_dump(mode="json"),
            key=str(search_id),
        )
    except Exception as exc:  # noqa: BLE001
        # A flaky broker mustn't break the surrounding write. Audit logs
        # are the source of truth for chain-of-custody; the SSE stream
        # is opportunistic.
        logger.warning(
            "kafka_publish_failed",
            event_type=event_type.value,
            search_id=search_id,
            topic=topic,
            error=str(exc),
        )
