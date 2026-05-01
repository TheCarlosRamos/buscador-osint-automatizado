"""Tests for the backend HTTP /health endpoint (Kafka connectivity)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.v1 import health as health_module
from src.core.config import KafkaSettings
from src.events.kafka import KafkaEventPublisher
from tests.unit.test_kafka_events import FakeProducer, _all_topics


def _build_app(publisher: KafkaEventPublisher | None) -> FastAPI:
    app = FastAPI()
    app.state.kafka_publisher = publisher
    app.include_router(health_module.router)
    return app


@pytest.mark.unit
def test_health_endpoint_returns_ok_when_all_topics_available():
    settings = KafkaSettings()
    producer = FakeProducer(topics=_all_topics(settings))
    publisher = KafkaEventPublisher(settings=settings, producer=producer)

    client = TestClient(_build_app(publisher))
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body == {"status": "ok", "kafka": {"status": "ok"}}


@pytest.mark.unit
def test_health_endpoint_returns_503_when_kafka_topics_missing():
    settings = KafkaSettings()
    publisher = KafkaEventPublisher(settings=settings, producer=FakeProducer(topics={}))

    client = TestClient(_build_app(publisher))
    response = client.get("/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "error"
    assert body["kafka"]["status"] == "error"
    assert "missing topics" in body["kafka"]["detail"]


@pytest.mark.unit
def test_health_endpoint_returns_503_when_publisher_not_initialized():
    client = TestClient(_build_app(publisher=None))
    response = client.get("/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "error"
    assert body["kafka"]["status"] == "error"
    assert "not initialized" in body["kafka"]["detail"]


@pytest.mark.unit
def test_health_endpoint_handles_producer_exceptions():
    class ExplodingProducer(FakeProducer):
        def list_topics(self, timeout: float = -1.0):
            raise RuntimeError("kafka unreachable")

    publisher = KafkaEventPublisher(settings=KafkaSettings(), producer=ExplodingProducer())

    client = TestClient(_build_app(publisher))
    response = client.get("/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "error"
    assert body["kafka"]["detail"] == "kafka unreachable"
