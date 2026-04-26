"""FastAPI application entry point.

Run locally:

    AUTH_JWT_SECRET_KEY=dev-only-secret \
    uvicorn src.main:app --reload --host 0.0.0.0 --port 8000

Swagger UI: http://localhost:8000/docs
ReDoc:      http://localhost:8000/redoc
OpenAPI:    http://localhost:8000/openapi.json
"""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.auth.router import router as auth_router
from src.queue.router import router as dlq_router


def _cors_origins() -> list[str]:
    """Read ``CORS_ALLOWED_ORIGINS`` (comma-separated) with a Vite dev default."""
    raw = os.environ.get("CORS_ALLOWED_ORIGINS", "http://localhost:5173").strip()
    if not raw:
        return []
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def create_app() -> FastAPI:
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
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"service": "buscador-osint-api", "status": "ok", "version": "0.1.0"}

    app.include_router(auth_router)
    app.include_router(dlq_router)
    return app


app = create_app()
