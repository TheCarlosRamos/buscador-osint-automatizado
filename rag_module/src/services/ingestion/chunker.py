from typing import Any

from langchain_text_splitters import RecursiveCharacterTextSplitter
from loguru import logger

from src.config import settings


class SemanticChunker:
    def __init__(self, chunk_size: int | None = None, chunk_overlap: int | None = None):
        self.text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size or settings.CHUNK_SIZE,
            chunk_overlap=chunk_overlap if chunk_overlap is not None else settings.CHUNK_OVERLAP,
            length_function=len,
            is_separator_regex=False,
        )

    def chunk_scrap(self, scrap_data: dict[str, Any], alvo_id: str, scrap_id: str) -> list[dict[str, Any]]:
        """
        Chunks a single scrap and attaches metadata.
        """
        text = scrap_data.get("text") or scrap_data.get("content") or scrap_data.get("raw_text")
        if not text:
            logger.warning(f"[INGESTION] No text content found in scrap {scrap_id}")
            return []

        metadata_source = {
            "fonte": scrap_data.get("fonte", "unknown"),
            "data": scrap_data.get("data") or scrap_data.get("date") or scrap_data.get("created_at"),
            "alvo_id": alvo_id,
            "scrap_id": scrap_id,
        }

        chunks = self.text_splitter.split_text(text)
        logger.info(f"[INGESTION] Chunked scrap {scrap_id} into {len(chunks)} chunks")

        chunked_data = []
        for i, chunk_text in enumerate(chunks):
            chunk_metadata = metadata_source.copy()
            chunk_metadata["chunk_index"] = i
            chunked_data.append({"text": chunk_text, "metadata": chunk_metadata})

        return chunked_data

    def chunk_all(self, scraps_data: list[dict[str, Any]], alvo_id: str) -> list[dict[str, Any]]:
        """
        Chunks multiple scraps.
        Each scrap_data is expected to have some identifier or we use its index.
        """
        all_chunks = []
        for scrap_data in scraps_data:
            scrap_id = scrap_data.get("id") or scrap_data.get("scrap_id", "unknown")
            all_chunks.extend(self.chunk_scrap(scrap_data, alvo_id, scrap_id))

        return all_chunks
