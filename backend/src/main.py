"""FastAPI application entry point.

Run locally:

    AUTH_JWT_SECRET_KEY=dev-only-secret \
    uvicorn src.main:app --reload --host 0.0.0.0 --port 8000

Swagger UI: http://localhost:8000/docs
ReDoc:      http://localhost:8000/redoc
OpenAPI:    http://localhost:8000/openapi.json
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware

from src.auth.router import router as auth_router
from src.dossier.router import router as dossier_router
from src.events.consumer import KafkaEventConsumer
from src.events.kafka import KafkaEventPublisher
from src.events.router import router as events_router
from src.evidence.router import router as evidence_router
from src.orchestration.router import router as orchestration_router
from src.queue.router import router as dlq_router


def _cors_origins() -> list[str]:
    """Read ``CORS_ALLOWED_ORIGINS`` (comma-separated) with a Vite dev default."""
    raw = os.environ.get("CORS_ALLOWED_ORIGINS", "http://localhost:5173").strip()
    if not raw:
        return []
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def create_app(
    *,
    kafka_publisher: KafkaEventPublisher | None = None,
    kafka_consumer: KafkaEventConsumer | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        publisher = kafka_publisher if kafka_publisher is not None else KafkaEventPublisher()
        app.state.kafka_publisher = publisher

        # The consumer is the SSE fan-out — it polls Kafka in a daemon
        # thread and pushes events into per-search asyncio.Queue
        # subscribers (#18 §3). Created with the same publisher so
        # unparseable messages get dead-lettered correctly.
        consumer = kafka_consumer if kafka_consumer is not None else KafkaEventConsumer(publisher=publisher)
        consumer.start(asyncio.get_running_loop())
        app.state.kafka_consumer = consumer

        try:
            yield
        finally:
            app.state.kafka_consumer = None
            consumer.stop()
            app.state.kafka_publisher = None
            producer = getattr(publisher, "_producer", None)
            flush = getattr(producer, "flush", None)
            if callable(flush):
                flush(0)

    app = FastAPI(
        title="Buscador OSINT API",
        version="0.1.0",
        description=(
            "Automated OSINT search backend for the PCDF (issue #62). "
            "All endpoints are LGPD-audited via the audit_logs table."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["health"])
    def health(request: Request, response: Response) -> dict[str, Any]:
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
        return {
            "service": "buscador-osint-api",
            "status": overall,
            "version": "0.1.0",
            "kafka": kafka_status,
        }

    app.include_router(auth_router)
    app.include_router(dlq_router)
    app.include_router(dossier_router)
    app.include_router(evidence_router)
    app.include_router(events_router)
    app.include_router(orchestration_router)
    return app


app = create_app()
