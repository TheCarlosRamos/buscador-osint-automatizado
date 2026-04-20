import time

from loguru import logger

from src.services.ingestion.chunker import SemanticChunker
from src.services.ingestion.embedder import Embedder
from src.services.ingestion.loader import MinIOLoader
from src.services.ingestion.qdrant_indexer import QdrantIndexer
from src.workers.celery_app import celery_app


@celery_app.task(bind=True, name="ingestion.process_scraps")
def process_scraps(self, alvo_id: str, scrap_ids: list[str], inquiry_id: str):
    return _process_scraps_logic(self, alvo_id, scrap_ids, inquiry_id)


def _process_scraps_logic(self, alvo_id: str, scrap_ids: list[str], inquiry_id: str):
    """
    Etapas do processamento:
    1. Baixar JSONs do MinIO
    2. Extrair conteúdo textual de cada scrap
    3. Aplicar chunking semântico
    4. Gerar embeddings
    5. Indexar chunks no Qdrant
    6. Atualizar status do job
    """
    if not scrap_ids:
        logger.warning(f"[INGESTION] Empty scrap_ids list for inquiry {inquiry_id}")
        return {
            "error": "No scraps to process",
            "total_scraps": 0,
            "inquiry_id": inquiry_id,
        }

    total_scraps = len(scrap_ids)
    start_time = time.time()

    loader = MinIOLoader()
    chunker = SemanticChunker()
    embedder = Embedder()
    indexer = QdrantIndexer()

    collection_name = f"inquiry_{inquiry_id}_{alvo_id}"

    self.update_state(
        state="PROGRESS",
        meta={
            "current": 0,
            "total": total_scraps,
            "stage": "LOADING",
            "inquiry_id": inquiry_id,
        },
    )
    logger.info(f"[INGESTION] Starting LOADING stage for {total_scraps} scraps")
    loading_start = time.time()
    scraps = loader.load_scraps(scrap_ids)
    loading_time = time.time() - loading_start
    logger.info(f"[INGESTION] Loading: {loading_time:.2f}s")

    self.update_state(
        state="PROGRESS",
        meta={
            "current": 1,
            "total": total_scraps,
            "stage": "CHUNKING",
            "inquiry_id": inquiry_id,
        },
    )
    logger.info("[INGESTION] Starting CHUNKING stage")
    chunking_start = time.time()
    all_chunks = chunker.chunk_all(scraps, alvo_id)
    chunking_time = time.time() - chunking_start
    logger.info(f"[INGESTION] Chunking: {chunking_time:.2f}s")

    self.update_state(
        state="PROGRESS",
        meta={
            "current": 2,
            "total": total_scraps,
            "stage": "EMBEDDING",
            "inquiry_id": inquiry_id,
        },
    )
    logger.info(f"[INGESTION] Starting EMBEDDING stage for {len(all_chunks)} chunks")
    embedding_start = time.time()
    chunks_with_embeddings = embedder.generate_embeddings(all_chunks)
    embedding_time = time.time() - embedding_start
    logger.info(f"[INGESTION] Embedding: {embedding_time:.2f}s")

    self.update_state(
        state="PROGRESS",
        meta={
            "current": 3,
            "total": total_scraps,
            "stage": "INDEXING",
            "inquiry_id": inquiry_id,
        },
    )
    logger.info("[INGESTION] Starting INDEXING stage")
    indexing_start = time.time()
    indexer.index_chunks(chunks_with_embeddings, collection_name, inquiry_id, embedder.vector_size)
    indexing_time = time.time() - indexing_start
    logger.info(f"[INGESTION] Indexing: {indexing_time:.2f}s")

    total_time = time.time() - start_time
    logger.info(f"[INGESTION] Task completed in {total_time:.2f}s")

    return {
        "total_scraps": len(scraps),
        "total_chunks": len(all_chunks),
        "collection": collection_name,
        "inquiry_id": inquiry_id,
        "timing": {
            "loading": loading_time,
            "chunking": chunking_time,
            "embedding": embedding_time,
            "indexing": indexing_time,
            "total": total_time,
        },
    }
