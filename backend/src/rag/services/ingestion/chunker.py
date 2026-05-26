from datetime import UTC, datetime
from typing import Any

import structlog
from langchain_text_splitters import RecursiveCharacterTextSplitter

from src.rag.config import settings

logger = structlog.get_logger(__name__)

SOURCE_TYPE_BY_FONTE = {
    "instagram": "rede_social",
    "facebook": "rede_social",
    "x": "rede_social",
    "twitter": "rede_social",
    "jusbrasil": "processo",
    "diario_oficial": "cadastro",
}


class SemanticChunker:
    """Service to split text into semantic chunks."""

    def __init__(self, chunk_size: int | None = None, chunk_overlap: int | None = None) -> None:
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
            logger.warning("no_text_content", scrap_id=scrap_id)
            return []

        fonte = scrap_data.get("fonte", "unknown")
        source_type = scrap_data.get("source_type") or SOURCE_TYPE_BY_FONTE.get(fonte, "noticia")
        source_date = scrap_data.get("data") or scrap_data.get("date") or scrap_data.get("created_at")
        metadata_source = {
            "fonte": fonte,
            "data": source_date,
            "date": source_date,
            "alvo_id": alvo_id,
            "scrap_id": scrap_id,
            "source_id": scrap_id,
            "source_type": source_type,
            "jurisdiction": scrap_data.get("jurisdiction"),
            "ingestion_date": datetime.now(UTC).date().isoformat(),
            "risk_level": scrap_data.get("risk_level", "baixo"),
            "tags": scrap_data.get("tags", []),
            "url": scrap_data.get("url") or scrap_data.get("source_url") or scrap_data.get("link"),
            "username": scrap_data.get("username") or scrap_data.get("user") or scrap_data.get("handle"),
            "handle": scrap_data.get("handle") or scrap_data.get("username") or scrap_data.get("user"),
            "profile": scrap_data.get("profile") or scrap_data.get("perfil") or scrap_data.get("account"),
            "profile_url": scrap_data.get("profile_url") or scrap_data.get("perfil_url"),
            "author": scrap_data.get("author") or scrap_data.get("autor"),
            "author_username": scrap_data.get("author_username") or scrap_data.get("autor_username"),
            "screen_name": scrap_data.get("screen_name"),
            "evidence_ids": scrap_data.get("evidence_ids") or [],
        }

        chunks = self.text_splitter.split_text(text)
        logger.info("chunked_scrap", scrap_id=scrap_id, num_chunks=len(chunks))

        chunked_data = []
        for i, chunk_text in enumerate(chunks):
            chunk_id = f"{scrap_id}_chunk_{i:03d}"
            chunk_metadata = metadata_source.copy()
            chunk_metadata["chunk_index"] = i
            chunk_metadata["chunk_id"] = chunk_id
            chunked_data.append(
                {
                    "chunk_id": chunk_id,
                    "source_id": scrap_id,
                    "source_type": source_type,
                    "text": chunk_text,
                    "entities": [],
                    "relations": [],
                    "metadata": chunk_metadata,
                    "rag_text": chunk_text,
                }
            )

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
