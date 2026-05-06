"""Unit tests for :mod:`src.events.publisher_helpers` (issue #18)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.core.config import KafkaSettings
from src.events.publisher_helpers import publish_event
from src.events.schemas import EventType


class _RecordingPublisher:
    def __init__(self, *, fail: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self._fail = fail

    def publish_json(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None:
        if self._fail:
            raise RuntimeError("broker down")
        self.calls.append({"topic": topic, "payload": payload, "key": key})


@pytest.mark.unit
class TestNoopWhenPublisherIsNone:
    def test_publish_event_with_none_publisher_is_noop(self):
        # Should not raise. Caller doesn't have to gate the call site.
        publish_event(
            None,
            event_type=EventType.SEARCH_STARTED,
            search_id=1,
        )


@pytest.mark.unit
class TestTopicRouting:
    """Pin the prefix → topic map. New event-type prefixes need to be
    routed explicitly; tests fail loudly when something falls through."""

    settings = KafkaSettings()

    def test_dossier_events_go_to_dossier_topic(self):
        publisher = _RecordingPublisher()
        publish_event(
            publisher,
            event_type=EventType.DOSSIER_GENERATION_STARTED,
            search_id=1,
            dossier_id=2,
            settings=self.settings,
        )
        assert publisher.calls[0]["topic"] == self.settings.dossier_events_topic

    def test_search_events_go_to_search_topic(self):
        publisher = _RecordingPublisher()
        publish_event(
            publisher,
            event_type=EventType.SEARCH_STARTED,
            search_id=1,
            settings=self.settings,
        )
        assert publisher.calls[0]["topic"] == self.settings.search_events_topic

    def test_etl_events_go_to_search_topic(self):
        publisher = _RecordingPublisher()
        publish_event(
            publisher,
            event_type=EventType.ETL_COMPLETED,
            search_id=1,
            settings=self.settings,
        )
        # ETL events ride the search-lifecycle topic so a single SSE
        # consumer keyed on search_id sees both ETL progress and final
        # search outcome without subscribing to two topics.
        assert publisher.calls[0]["topic"] == self.settings.search_events_topic

    def test_scraper_events_go_to_search_topic(self):
        publisher = _RecordingPublisher()
        publish_event(
            publisher,
            event_type=EventType.SCRAPER_COMPLETED,
            search_id=1,
            settings=self.settings,
        )
        assert publisher.calls[0]["topic"] == self.settings.search_events_topic


@pytest.mark.unit
class TestPayloadShape:
    settings = KafkaSettings()

    def test_payload_carries_required_canonical_fields(self):
        publisher = _RecordingPublisher()
        publish_event(
            publisher,
            event_type=EventType.DOSSIER_GENERATION_STARTED,
            search_id=42,
            dossier_id=99,
            user_id=7,
            details={"stage": "kickoff"},
            settings=self.settings,
        )
        payload = publisher.calls[0]["payload"]
        # All five canonical fields the SSE consumer relies on.
        assert payload["event_type"] == "DOSSIER_GENERATION_STARTED"
        assert payload["search_id"] == "42"
        assert payload["dossier_id"] == "99"
        assert payload["user_id"] == "7"
        assert "timestamp" in payload
        assert payload["details"] == {"stage": "kickoff"}

    def test_missing_dossier_and_user_are_zeroed(self):
        publisher = _RecordingPublisher()
        publish_event(
            publisher,
            event_type=EventType.SEARCH_STARTED,
            search_id=1,
            settings=self.settings,
        )
        payload = publisher.calls[0]["payload"]
        # The schema requires both fields — we send "0" so the SSE
        # consumer can treat it as "absent" rather than failing
        # validation.
        assert payload["dossier_id"] == "0"
        assert payload["user_id"] == "0"

    def test_key_is_search_id_for_kafka_partitioning(self):
        publisher = _RecordingPublisher()
        publish_event(
            publisher,
            event_type=EventType.SEARCH_STARTED,
            search_id=42,
            settings=self.settings,
        )
        # Keying by search_id gives the SSE consumer per-search ordering
        # within a partition (Kafka guarantees ordering per key).
        assert publisher.calls[0]["key"] == "42"

    def test_payload_round_trips_through_json(self):
        publisher = _RecordingPublisher()
        publish_event(
            publisher,
            event_type=EventType.DOSSIER_GENERATION_PROGRESS,
            search_id=1,
            details={"stage": "evidence_captured", "evidence_id": 5},
            settings=self.settings,
        )
        # The publisher is fed a dict; the wire format is JSON. Verify
        # the dict serialises cleanly so a Kafka consumer that expects
        # plain JSON sees what we expect.
        serialised = json.dumps(publisher.calls[0]["payload"])
        assert "DOSSIER_GENERATION_PROGRESS" in serialised


@pytest.mark.unit
class TestErrorSwallowing:
    def test_broker_failure_does_not_raise(self):
        """A flaky broker mustn't break the surrounding business operation.
        The audit log is the source of truth; the SSE stream is
        opportunistic. Exception is logged at WARNING and swallowed."""
        publisher = _RecordingPublisher(fail=True)
        # No exception escapes; a regression here would crash whichever
        # service called us mid-transaction.
        publish_event(
            publisher,
            event_type=EventType.SEARCH_STARTED,
            search_id=1,
        )
