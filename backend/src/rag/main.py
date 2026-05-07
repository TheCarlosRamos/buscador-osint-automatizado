"""Standalone RAG app kept for local/domain-level tests.

Production mounts these routers through ``src.main``.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.rag.config import load_vault_secrets_once
from src.rag.db.qdrant_client import close_qdrant_client
from src.rag.router import router as rag_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    load_vault_secrets_once()
    try:
        yield
    finally:
        close_qdrant_client()


app = FastAPI(
    title="RAG Module API",
    description="API for the OSINT Automated Search RAG module.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(rag_router)


@app.get("/")
def root():
    return {"message": "Welcome to the RAG Module API. Use /api/v1/health to check dependencies."}
