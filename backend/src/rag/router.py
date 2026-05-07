"""Router aggregation for the RAG domain."""

from fastapi import APIRouter

from src.rag.api.v1 import dossie, health, ingestion, timeline, vinculos

router = APIRouter(prefix="/api/v1")
router.include_router(dossie.router)
router.include_router(health.router)
router.include_router(ingestion.router)
router.include_router(timeline.router)
router.include_router(vinculos.router)
