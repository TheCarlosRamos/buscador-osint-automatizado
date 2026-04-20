import json
import os

import pytest
from loguru import logger
from qdrant_client import QdrantClient

from src.config import settings
from src.services.ingestion.chunker import SemanticChunker
from src.services.ingestion.embedder import Embedder
from src.services.ingestion.loader import MinIOLoader
from src.services.ingestion.qdrant_indexer import QdrantIndexer

# Detect if running in CI environment
IS_CI = os.getenv("CI", "false").lower() == "true"


@pytest.fixture
def mock_scraps_batch():
    """Múltiplos scraps para teste de batch."""
    return [
        {
            "id": "scrap_001",
            "fonte": "instagram",
            "data": "2024-04-15",
            "text": "João Silva e Pedro Costa em reunião na sede da empresa.",
        },
        {
            "id": "scrap_002",
            "fonte": "jusbrasil",
            "data": "2024-03-20",
            "text": "Processo envolvendo João Silva e Ana Beatriz. Audiência marcada.",
        },
        {
            "id": "scrap_003",
            "fonte": "diario_oficial",
            "data": "2024-02-10",
            "text": "Nomeação de Pedro Costa para cargo público. Assinado por João Silva.",
        },
    ]


@pytest.fixture
def minio_loader(mock_scraps_batch):
    """Fixture para o MinIOLoader real (usado tanto local quanto em CI com serviços)."""
    loader = MinIOLoader()

    # Garantir que o bucket existe
    try:
        loader.s3_client.create_bucket(Bucket=settings.MINIO_BUCKET_NAME)
    except Exception as e:
        logger.debug(f"Bucket might already exist: {e}")

    # Upload de scraps de teste
    for scrap in mock_scraps_batch:
        loader.s3_client.put_object(
            Bucket=settings.MINIO_BUCKET_NAME,
            Key=f"{scrap['id']}.json",
            Body=json.dumps(scrap).encode("utf-8"),
        )

    return loader


@pytest.fixture
def qdrant_client_fixture():
    """Fixture para o QdrantClient real."""
    return QdrantClient(host=settings.QDRANT_HOST, port=settings.QDRANT_PORT)


@pytest.fixture
def managed_collection(qdrant_client_fixture):
    """
    Fixture que garante a deleção da coleção após o teste (Teardown).
    Retorna uma factory para registrar nomes de coleções que precisam de limpeza.
    """
    collections_to_delete = []

    def _factory(name):
        collections_to_delete.append(name)
        return name

    yield _factory

    for name in collections_to_delete:
        try:
            logger.info(f"[TEST] Cleaning up collection: {name}")
            qdrant_client_fixture.delete_collection(name)
        except Exception as e:
            logger.warning(f"[TEST] Failed to cleanup collection {name}: {e}")


@pytest.fixture
def pipeline_components(minio_loader, qdrant_client_fixture):
    """Todos os componentes da pipeline usando instâncias reais."""
    indexer = QdrantIndexer()
    indexer.client = qdrant_client_fixture
    return {
        "loader": minio_loader,
        "chunker": SemanticChunker(chunk_size=100, chunk_overlap=0),
        "embedder": Embedder(model_name="paraphrase-multilingual-MiniLM-L12-v2"),
        "indexer": indexer,
    }


@pytest.fixture
def mock_large_scrap():
    """Gera um scrap com texto longo para testar multi-chunking."""
    return {
        "id": "scrap_longo",
        "fonte": "jusbrasil",
        "data": "2024-01-01",
        "text": "Conteúdo repetitivo " * 100,  # ~1800 caracteres
    }
