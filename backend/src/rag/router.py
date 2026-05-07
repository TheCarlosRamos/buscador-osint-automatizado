"""Router aggregation for the RAG domain."""

from fastapi import APIRouter

from src.rag.api.v1 import health, ingestion, vinculos

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
router.include_router(ingestion.router)
router.include_router(vinculos.router)
