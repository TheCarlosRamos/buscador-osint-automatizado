import time
from typing import Any

import structlog

from src.rag.config import load_vault_secrets_once
from src.rag.services.extraction.ner_spacy import EntityExtractor
from src.rag.services.ingestion.chunker import SemanticChunker
from src.rag.services.ingestion.embedder import Embedder
from src.rag.services.ingestion.loader import SeaweedFSLoader
from src.rag.services.ingestion.qdrant_indexer import QdrantIndexer
from src.rag.workers.celery_app import celery_app

logger = structlog.get_logger(__name__)


@celery_app.task(bind=True, name="ingestion.process_scraps")
def process_scraps(self, alvo_id: str, scrap_ids: list[str], inquiry_id: str):
    return _process_scraps_logic(self, alvo_id, scrap_ids, inquiry_id)


@celery_app.task(bind=True, name="src.rag.workers.process_etl_scraps")
def process_etl_scraps(
    self,
    alvo_id: str,
    scraps_data: list[dict[str, Any]],
    inquiry_id: str,
    search_id: int | None = None,
):
    return _process_etl_scraps_logic(
        self,
        alvo_id=alvo_id,
        scraps_data=scraps_data,
        inquiry_id=inquiry_id,
        search_id=search_id,
    )


def _process_scraps_logic(self, alvo_id: str, scrap_ids: list[str], inquiry_id: str):
    """
    Etapas do processamento:
    1. Baixar JSONs do SeaweedFS
    2. Extrair conteúdo textual de cada scrap
    3. Aplicar chunking semântico
    4. Extrair entidades e relações
    5. Gerar embeddings usando rag_text
    6. Indexar chunks enriquecidos no Qdrant
    7. Atualizar status do job
    """
    if not scrap_ids:
        logger.warning("empty_scrap_ids", inquiry_id=inquiry_id)
        return {
            "error": "No scraps to process",
            "total_scraps": 0,
            "inquiry_id": inquiry_id,
        }

    total_scraps = len(scrap_ids)
    start_time = time.time()

    load_vault_secrets_once()
    loader = SeaweedFSLoader()

    self.update_state(
        state="PROGRESS",
        meta={
            "current": 0,
            "total": total_scraps,
            "stage": "LOADING",
            "inquiry_id": inquiry_id,
        },
    )
    logger.info("starting_loading_stage", total_scraps=total_scraps)
    loading_start = time.time()
    scraps = loader.load_scraps(scrap_ids)
    loading_time = time.time() - loading_start
    logger.info("loading_stage_completed", loading_time_s=loading_time)

    return _process_loaded_scraps_logic(
        self,
        alvo_id=alvo_id,
        scraps=scraps,
        inquiry_id=inquiry_id,
        total_scraps=total_scraps,
        start_time=start_time,
        loading_time=loading_time,
    )


def _process_etl_scraps_logic(
    self,
    *,
    alvo_id: str,
    scraps_data: list[dict[str, Any]],
    inquiry_id: str,
    search_id: int | None = None,
):
    """Process ETL-normalized scraps without requiring an ingestion endpoint.

    This is the internal bridge used by the main search pipeline after ETL has
    loaded/minimized the scraper result. The public ``/ingestion/process``
    endpoint still accepts SeaweedFS IDs; this path receives the already
    normalized JSON payload in-memory from Celery.
    """
    if not scraps_data:
        logger.warning("empty_etl_scraps", inquiry_id=inquiry_id, search_id=search_id)
        return {
            "error": "No ETL scraps to process",
            "total_scraps": 0,
            "inquiry_id": inquiry_id,
            "search_id": search_id,
        }

    load_vault_secrets_once()
    start_time = time.time()
    total_scraps = len(scraps_data)

    self.update_state(
        state="PROGRESS",
        meta={
            "current": 0,
            "total": total_scraps,
            "stage": "RECEIVED_ETL",
            "inquiry_id": inquiry_id,
            "search_id": search_id,
        },
    )
    logger.info(
        "starting_etl_rag_ingestion",
        total_scraps=total_scraps,
        inquiry_id=inquiry_id,
        search_id=search_id,
        alvo_id=alvo_id,
    )

    return _process_loaded_scraps_logic(
        self,
        alvo_id=alvo_id,
        scraps=scraps_data,
        inquiry_id=inquiry_id,
        total_scraps=total_scraps,
        start_time=start_time,
        loading_time=0.0,
        extra_result={"search_id": search_id},
    )


def _process_loaded_scraps_logic(
    self,
    *,
    alvo_id: str,
    scraps: list[dict[str, Any]],
    inquiry_id: str,
    total_scraps: int,
    start_time: float,
    loading_time: float,
    extra_result: dict[str, Any] | None = None,
):
    chunker = SemanticChunker()
    extractor = EntityExtractor()
    embedder = Embedder()
    indexer = QdrantIndexer()

    collection_name = f"inquiry_{inquiry_id}_{alvo_id}"

    self.update_state(
        state="PROGRESS",
        meta={
            "current": 1,
            "total": total_scraps,
            "stage": "CHUNKING",
            "inquiry_id": inquiry_id,
        },
    )
    logger.info("starting_chunking_stage")
    chunking_start = time.time()
    all_chunks = chunker.chunk_all(scraps, alvo_id)
    chunking_time = time.time() - chunking_start
    logger.info("chunking_stage_completed", chunking_time_s=chunking_time)

    self.update_state(
        state="PROGRESS",
        meta={
            "current": 2,
            "total": total_scraps,
            "stage": "EXTRACTION",
            "inquiry_id": inquiry_id,
        },
    )
    logger.info("starting_extraction_stage", num_chunks=len(all_chunks))
    extraction_start = time.time()
    enriched_chunks = extractor.enrich_chunks(all_chunks)
    extraction_time = time.time() - extraction_start
    logger.info("extraction_stage_completed", extraction_time_s=extraction_time)

    self.update_state(
        state="PROGRESS",
        meta={
            "current": 3,
            "total": total_scraps,
            "stage": "EMBEDDING",
            "inquiry_id": inquiry_id,
        },
    )
    logger.info("starting_embedding_stage", num_chunks=len(enriched_chunks))
    embedding_start = time.time()
    chunks_with_embeddings = embedder.generate_embeddings(enriched_chunks)
    embedding_time = time.time() - embedding_start
    logger.info("embedding_stage_completed", embedding_time_s=embedding_time)

    self.update_state(
        state="PROGRESS",
        meta={
            "current": 4,
            "total": total_scraps,
            "stage": "INDEXING",
            "inquiry_id": inquiry_id,
        },
    )
    logger.info("starting_indexing_stage")
    indexing_start = time.time()
    indexer.index_chunks(chunks_with_embeddings, collection_name, inquiry_id, embedder.vector_size)
    indexing_time = time.time() - indexing_start
    logger.info("indexing_stage_completed", indexing_time_s=indexing_time)

    total_time = time.time() - start_time
    logger.info("task_completed", total_time_s=total_time)

    return {
        "total_scraps": len(scraps),
        "total_chunks": len(all_chunks),
        "collection": collection_name,
        "inquiry_id": inquiry_id,
        **(extra_result or {}),
        "timing": {
            "loading": loading_time,
            "chunking": chunking_time,
            "extraction": extraction_time,
            "embedding": embedding_time,
            "indexing": indexing_time,
            "total": total_time,
        },
    }
