import os

import httpx
from fastapi import APIRouter

from src.config import settings

router = APIRouter()


@router.get("/health")
async def health_check():
    status = {
        "status": "ok",
        "neo4j": "unknown",
        "qdrant": "unknown",
        "redis": "unknown",
        "kafka": "unknown",
        "ollama": "unknown",
    }

    # Check Neo4j
    try:
        from neo4j import GraphDatabase

        driver = GraphDatabase.driver(settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD))
        driver.verify_connectivity()
        status["neo4j"] = "ok"
        driver.close()
    except Exception as e:
        status["neo4j"] = f"error: {str(e)}"
        status["status"] = "error"

    # Check Qdrant
    try:
        from qdrant_client import QdrantClient

        client = QdrantClient(host=settings.QDRANT_HOST, port=settings.QDRANT_PORT)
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

    # Check Kafka and required topics
    try:
        from confluent_kafka import Producer

        bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
        required_topics = list(
            dict.fromkeys(
                [
                    os.getenv("KAFKA_DOSSIER_EVENTS_TOPIC", "dossier.events"),
                    os.getenv("KAFKA_SEARCH_EVENTS_TOPIC", "search.events"),
                    os.getenv("KAFKA_SYSTEM_ALERTS_TOPIC", "system.alerts"),
                    os.getenv("KAFKA_DEAD_LETTER_TOPIC", "events.dead-letter"),
                ]
            )
        )

        producer = Producer({"bootstrap.servers": bootstrap_servers, "client.id": "rag-health-check"})
        metadata = producer.list_topics(timeout=10)
        topics_metadata = metadata.topics or {}

        missing_topics = []
        inactive_topics = []

        for topic in required_topics:
            topic_metadata = topics_metadata.get(topic)
            if topic_metadata is None:
                missing_topics.append(topic)
            elif topic_metadata.error is not None:
                inactive_topics.append(f"{topic} ({topic_metadata.error})")

        if missing_topics or inactive_topics:
            details = []
            if missing_topics:
                details.append(f"missing topics: {', '.join(missing_topics)}")
            if inactive_topics:
                details.append(f"inactive topics: {', '.join(inactive_topics)}")
            status["kafka"] = f"error: {'; '.join(details)}"
            status["status"] = "error"
        else:
            status["kafka"] = "ok"
    except Exception as e:
        status["kafka"] = f"error: {str(e)}"
        status["status"] = "error"

    # Check Ollama
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"{settings.OLLAMA_BASE_URL}/api/tags")
            if resp.status_code == 200:
                models = resp.json().get("models", [])
                if any(m.get("name") == settings.LLM_MODEL_NAME for m in models):
                    status["ollama"] = "ok"
                else:
                    status["ollama"] = f"model {settings.LLM_MODEL_NAME} not loaded"
                    status["status"] = "warning"
            else:
                status["ollama"] = f"error: status code {resp.status_code}"
                status["status"] = "error"
    except Exception as e:
        status["ollama"] = f"error: {str(e)}"
        status["status"] = "error"

    return status
