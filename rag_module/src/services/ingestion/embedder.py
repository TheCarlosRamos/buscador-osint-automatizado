from typing import Any

from loguru import logger
from sentence_transformers import SentenceTransformer

from src.config import settings


class Embedder:
    def __init__(self, model_name: str = None):
        self.model_name = model_name or settings.EMBEDDING_MODEL_NAME
        logger.info(f"[INGESTION] Loading embedding model: {self.model_name}")
        try:
            self.model = SentenceTransformer(self.model_name)
        except Exception as e:
            logger.error(f"[INGESTION] Failed to load model {self.model_name}: {e}")
            fallback_model = "all-MiniLM-L6-v2"
            logger.info(f"[INGESTION] Falling back to model: {fallback_model}")
            self.model = SentenceTransformer(fallback_model)

    @property
    def vector_size(self) -> int:
        """Returns the dimension of the embeddings produced by the model."""
        return self.model.get_sentence_embedding_dimension()

    def generate_embeddings(self, chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        Generates embeddings for a list of chunks in batch.
        """
        if not chunks:
            return []

        texts = [chunk["text"] for chunk in chunks]
        logger.info(f"[INGESTION] Generating embeddings for {len(texts)} chunks")

        try:
            embeddings = self.model.encode(texts, show_progress_bar=False)

            for i, chunk in enumerate(chunks):
                chunk["embedding"] = embeddings[i].tolist()

            return chunks
        except Exception as e:
            logger.error(f"[INGESTION] Error generating embeddings: {e}")
            return []
