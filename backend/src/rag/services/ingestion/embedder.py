from typing import Any

import structlog
from sentence_transformers import SentenceTransformer

from src.rag.config import settings

logger = structlog.get_logger(__name__)


class Embedder:
    """Service to generate embeddings for text chunks."""

    def __init__(self, model_name: str | None = None) -> None:
        self.model_name = model_name or settings.EMBEDDING_MODEL_NAME
        logger.info("loading_embedding_model", model_name=self.model_name)
        try:
            self.model = SentenceTransformer(self.model_name)
        except Exception as e:  # noqa: BLE001
            logger.error("failed_to_load_model", model_name=self.model_name, error=str(e))
            fallback_model = "all-MiniLM-L6-v2"
            logger.info("falling_back_to_model", fallback_model=fallback_model)
            self.model = SentenceTransformer(fallback_model)

    @property
    def vector_size(self) -> int:
        """Returns the dimension of the embeddings produced by the model."""
        return self.model.get_embedding_dimension()

    def generate_embeddings(self, chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        Generates embeddings for a list of chunks in batch.
        """
        if not chunks:
            return []

        texts = [chunk.get("rag_text") or chunk["text"] for chunk in chunks]
        logger.info("generating_embeddings", num_chunks=len(texts))

        try:
            embeddings = self.model.encode(texts, show_progress_bar=False)

            for i, chunk in enumerate(chunks):
                chunk["embedding"] = embeddings[i].tolist()

            return chunks
        except Exception as e:  # noqa: BLE001
            logger.error("error_generating_embeddings", error=str(e))
            return []
