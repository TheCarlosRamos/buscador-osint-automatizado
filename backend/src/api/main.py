"""FastAPI application for the backend service.

Exposes:
    GET    /health                       — Kafka-aware health probe (issue #87)
    GET    /api/admin/dlq                — DLQ admin (existing queue router)
    POST   /api/admin/dlq/{id}/replay
    DELETE /api/admin/dlq
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.api.v1 import health
from src.events.kafka import KafkaEventPublisher
from src.queue.router import router as queue_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    publisher = KafkaEventPublisher()
    app.state.kafka_publisher = publisher
    try:
        yield
    finally:
        app.state.kafka_publisher = None
        producer = getattr(publisher, "_producer", None)
        flush = getattr(producer, "flush", None)
        if callable(flush):
            flush(0)


app = FastAPI(
    title="Buscador OSINT Backend API",
    description="Backend HTTP surface for the Buscador OSINT system.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(health.router)
app.include_router(queue_router)
