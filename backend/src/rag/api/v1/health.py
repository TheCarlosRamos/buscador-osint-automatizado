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
        "ollama": "unknown",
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

    # Check Ollama
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"{settings.OLLAMA_BASE_URL}/api/tags")
            if resp.status_code == 200:
                models = {m.get("name") for m in resp.json().get("models", [])}
                configured = settings.LLM_MODEL_NAME
                resolved = configured if configured in models else f"{configured}:latest"
                if configured in models or resolved in models:
                    status["ollama"] = "ok"
                else:
                    status["ollama"] = f"model {configured} not loaded"
                    status["status"] = "warning"
            else:
                status["ollama"] = f"error: status code {resp.status_code}"
                status["status"] = "error"
    except Exception as e:
        status["ollama"] = f"error: {str(e)}"
        status["status"] = "error"

    return status
