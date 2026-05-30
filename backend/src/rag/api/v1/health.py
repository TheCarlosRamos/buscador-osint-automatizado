import httpx
from fastapi import APIRouter

from src.rag.config import settings
from src.rag.db.qdrant_client import get_qdrant_client

router = APIRouter()


@router.get("/health")
async def health_check():
    status = {
        "status": "ok",
        "seaweedfs": "unknown",
        "qdrant": "unknown",
        "redis": "unknown",
        "llm": "unknown",
    }

    # Check SeaweedFS (S3 API)
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"{settings.SEAWEEDFS_ENDPOINT_URL}/status")
            if resp.status_code == 200:
                status["seaweedfs"] = "ok"
            else:
                status["seaweedfs"] = f"error: status code {resp.status_code}"
                status["status"] = "error"
    except Exception as e:
        status["seaweedfs"] = f"error: {str(e)}"
        status["status"] = "error"

    # Check Qdrant
    try:
        client = get_qdrant_client()
        client.get_collections()
        status["qdrant"] = "ok"
    except Exception as e:
        status["qdrant"] = f"error: {str(e)}"
        status["status"] = "error"

    # Check Redis
    try:
        from redis import asyncio as aioredis

        redis = await aioredis.from_url(settings.REDIS_URL)
        await redis.ping()
        status["redis"] = "ok"
        await redis.aclose()
    except Exception as e:
        status["redis"] = f"error: {str(e)}"
        status["status"] = "error"

    # Check LLM provider configuration without sending data to the external API.
    if settings.OPENROUTER_API_KEY:
        status["llm"] = {
            "provider": settings.LLM_PROVIDER,
            "model": settings.OPENROUTER_MODEL,
            "base_url": settings.OPENROUTER_BASE_URL,
            "status": "configured",
        }
    else:
        status["llm"] = {
            "provider": settings.LLM_PROVIDER,
            "model": settings.OPENROUTER_MODEL,
            "base_url": settings.OPENROUTER_BASE_URL,
            "status": "missing OPENROUTER_API_KEY",
        }
        status["status"] = "warning"

    return status
