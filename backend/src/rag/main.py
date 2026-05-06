"""Standalone RAG app kept for local/domain-level tests.

Production mounts these routers through ``src.main``.
"""

from fastapi import FastAPI

from src.rag.router import router as rag_router

app = FastAPI(
    title="RAG Module API",
    description="API for the OSINT Automated Search RAG module.",
    version="0.1.0",
)

app.include_router(rag_router)


@app.get("/")
def root():
    return {"message": "Welcome to the RAG Module API. Use /api/v1/health to check dependencies."}
