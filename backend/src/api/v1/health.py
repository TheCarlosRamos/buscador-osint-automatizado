"""Backend health endpoint, including Kafka connectivity check."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response, status

from src.events.kafka import KafkaEventPublisher

router = APIRouter()


@router.get("/health")
def health_check(request: Request, response: Response) -> dict[str, Any]:
    publisher: KafkaEventPublisher | None = getattr(request.app.state, "kafka_publisher", None)

    if publisher is None:
        kafka_status: dict[str, Any] = {"status": "error", "detail": "kafka publisher not initialized"}
    else:
        try:
            kafka_status = publisher.health_check()
        except Exception as exc:
            kafka_status = {"status": "error", "detail": str(exc)}

    overall = "ok" if kafka_status["status"] == "ok" else "error"
    if overall != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": overall, "kafka": kafka_status}
