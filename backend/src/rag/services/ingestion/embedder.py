import os
import tempfile
from pathlib import Path
from typing import Any

import structlog
from sentence_transformers import SentenceTransformer

from src.rag.config import settings

logger = structlog.get_logger(__name__)


def _resolve_cache_folder() -> str | None:
    cache_root = (
        os.getenv("SENTENCE_TRANSFORMERS_HOME")
        or os.getenv("HF_HOME")
        or str(Path(tempfile.gettempdir()) / "hf-cache" / "sentence-transformers")
    )
    cache_path = Path(cache_root)
    try:
        cache_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("embedding_cache_unavailable", cache_folder=str(cache_path), error=str(exc))
        return None
    return str(cache_path)


class Embedder:
    """Service to generate embeddings for text chunks."""

    def __init__(self, model_name: str | None = None) -> None:
        self.model_name = model_name or settings.EMBEDDING_MODEL_NAME
        self.cache_folder = _resolve_cache_folder()
        logger.info("loading_embedding_model", model_name=self.model_name, cache_folder=self.cache_folder)
        try:
            self.model = self._load_model(self.model_name)
        except Exception as e:  # noqa: BLE001
            logger.error("failed_to_load_model", model_name=self.model_name, error=str(e))
            fallback_model = "all-MiniLM-L6-v2"
            logger.info("falling_back_to_model", fallback_model=fallback_model)
            self.model = self._load_model(fallback_model)

    def _load_model(self, model_name: str) -> SentenceTransformer:
        kwargs = {"cache_folder": self.cache_folder} if self.cache_folder else {}
        return SentenceTransformer(model_name, **kwargs)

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
