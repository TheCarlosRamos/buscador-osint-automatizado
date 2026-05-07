import uuid
from typing import Any

import structlog
from qdrant_client.http import models

from src.rag.db.qdrant_client import get_qdrant_client

logger = structlog.get_logger(__name__)


class QdrantIndexer:
    """Service to index embeddings into Qdrant."""

    def __init__(self) -> None:
        self.client = get_qdrant_client()

    def ensure_collection(self, collection_name: str, vector_size: int) -> None:
        """
        Creates collection if it doesn't exist.
        """
        collections = self.client.get_collections().collections
        exists = any(c.name == collection_name for c in collections)

        if not exists:
            logger.info("creating_collection", collection_name=collection_name, size=vector_size)
            self.client.create_collection(
                collection_name=collection_name,
                vectors_config=models.VectorParams(size=vector_size, distance=models.Distance.COSINE),
            )

    def index_chunks(
        self,
        chunks: list[dict[str, Any]],
        collection_name: str,
        inquiry_id: str,
        vector_size: int,
    ) -> None:
        """
        Indexes chunks into Qdrant.
        """
        if not chunks:
            return

        self.ensure_collection(collection_name, vector_size)

        points = []
        for chunk in chunks:
            metadata = chunk["metadata"]
            chunk_id = chunk.get("chunk_id") or metadata.get("chunk_id")
            source_id = chunk.get("source_id") or metadata.get("source_id") or metadata.get("scrap_id")
            payload = {
                "chunk_id": chunk_id,
                "source_id": source_id,
                "source_type": chunk.get("source_type") or metadata.get("source_type"),
                "text": chunk["text"],
                "rag_text": chunk.get("rag_text") or chunk["text"],
                "entities": chunk.get("entities", []),
                "relations": chunk.get("relations", []),
                "metadata": metadata,
                "fonte": metadata.get("fonte"),
                "data_criacao": metadata.get("data") or metadata.get("date"),
                "alvo_id": metadata.get("alvo_id"),
                "scrap_id": metadata.get("scrap_id"),
                "inquiry_id": inquiry_id,
                "chunk_index": metadata.get("chunk_index"),
            }

            # Gerar ID determinístico por inquérito, scrap e chunk para preservar a cadeia de custódia.
            # Usamos um namespace fixo para garantir consistência
            namespace = uuid.NAMESPACE_DNS
            source_chunk_key = chunk_id or f"{source_id}_{metadata.get('chunk_index')}"
            deterministic_key = f"{inquiry_id}:{source_chunk_key}"
            deterministic_id = str(uuid.uuid5(namespace, deterministic_key))

            points.append(models.PointStruct(id=deterministic_id, vector=chunk["embedding"], payload=payload))

        logger.info("upserting_points", num_points=len(points), collection_name=collection_name)
        self.client.upsert(collection_name=collection_name, points=points)
