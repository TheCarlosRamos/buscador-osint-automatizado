"""Tests for the backend HTTP /health endpoint (Kafka connectivity)."""

import pytest
from fastapi.testclient import TestClient

from src.core.config import KafkaSettings
from src.events.kafka import KafkaEventPublisher
from src.main import create_app
from tests.unit.test_kafka_events import FakeProducer, _all_topics


def _client(publisher: KafkaEventPublisher | None) -> TestClient:
    app = create_app(kafka_publisher=publisher)
    return TestClient(app)


@pytest.mark.unit
def test_health_endpoint_returns_ok_when_all_topics_available():
    settings = KafkaSettings()
    producer = FakeProducer(topics=_all_topics(settings))
    publisher = KafkaEventPublisher(settings=settings, producer=producer)

    with _client(publisher) as client:
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "buscador-osint-api"
    assert body["status"] == "ok"
    assert body["kafka"] == {"status": "ok"}


@pytest.mark.unit
def test_health_endpoint_returns_503_when_kafka_topics_missing():
    publisher = KafkaEventPublisher(settings=KafkaSettings(), producer=FakeProducer(topics={}))

    with _client(publisher) as client:
        response = client.get("/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "error"
    assert body["kafka"]["status"] == "error"
    assert "missing topics" in body["kafka"]["detail"]


@pytest.mark.unit
def test_health_endpoint_handles_producer_exceptions():
    class ExplodingProducer(FakeProducer):
        def list_topics(self, timeout: float = -1.0):
            raise RuntimeError("kafka unreachable")

    publisher = KafkaEventPublisher(settings=KafkaSettings(), producer=ExplodingProducer())

    with _client(publisher) as client:
        response = client.get("/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "error"
    assert body["kafka"]["detail"] == "kafka unreachable"
