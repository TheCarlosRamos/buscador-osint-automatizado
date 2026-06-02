import json
import os

import pytest
import structlog
from qdrant_client import QdrantClient

from src.rag.config import settings
from src.rag.services.ingestion.chunker import SemanticChunker
from src.rag.services.ingestion.embedder import Embedder
from src.rag.services.ingestion.loader import SeaweedFSLoader
from src.rag.services.ingestion.qdrant_indexer import QdrantIndexer

logger = structlog.get_logger(__name__)

# Detect if running in CI environment
IS_CI = os.getenv("CI", "false").lower() == "true"


def _service_unavailable(exc: Exception) -> bool:
    message = str(exc).lower()
    unavailable_markers = (
        "could not connect",
        "connection refused",
        "endpointconnectionerror",
        "operation not permitted",
        "max retries exceeded",
        "failed to establish",
    )
    return any(marker in message for marker in unavailable_markers)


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
def seaweedfs_loader(mock_scraps_batch):
    """Fixture para o SeaweedFSLoader real ou mock em CI."""
    loader = SeaweedFSLoader()

    if IS_CI:
        from unittest.mock import MagicMock

        loader.s3_client = MagicMock()

        # Simular armazenamento interno para o mock
        storage = {f"{s['id']}.json": json.dumps(s).encode("utf-8") for s in mock_scraps_batch}

        def mock_get_object(Bucket, Key):  # noqa: N803
            if Key in storage:
                mock_body = MagicMock()
                mock_body.read.return_value = storage[Key]
                return {"Body": mock_body}
            from botocore.exceptions import ClientError

            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")

        loader.s3_client.get_object.side_effect = mock_get_object

        # Mock put_object para aceitar novos arquivos
        def mock_put_object(Bucket, Key, Body):  # noqa: N803
            storage[Key] = Body
            return {}

        loader.s3_client.put_object.side_effect = mock_put_object

        return loader

    # Garantir que o bucket existe (Ambiente local)
    try:
        loader.s3_client.create_bucket(Bucket=settings.SEAWEEDFS_BUCKET_NAME)
    except Exception as e:
        logger.debug("bucket_might_already_exist", error=str(e))

    # Upload de scraps de teste
    for scrap in mock_scraps_batch:
        try:
            loader.s3_client.put_object(
                Bucket=settings.SEAWEEDFS_BUCKET_NAME,
                Key=f"{scrap['id']}.json",
                Body=json.dumps(scrap).encode("utf-8"),
            )
        except Exception as exc:
            if _service_unavailable(exc):
                pytest.skip(f"SeaweedFS indisponível para testes de integração RAG: {exc}")
            raise

    return loader


@pytest.fixture
def qdrant_client_fixture():
    """Fixture para o QdrantClient real ou mock em CI."""
    if IS_CI:
        from unittest.mock import MagicMock

        mock_client = MagicMock()

        # Estado interno do mock para simular o banco vetorial
        mock_storage = {}  # collection_name -> list of points

        def mock_upsert(collection_name, points):
            if collection_name not in mock_storage:
                mock_storage[collection_name] = []
            existing_ids = {p.id for p in mock_storage[collection_name]}
            for p in points:
                if p.id in existing_ids:
                    mock_storage[collection_name] = [x for x in mock_storage[collection_name] if x.id != p.id]
                mock_storage[collection_name].append(p)

        def mock_scroll(collection_name, **kwargs):
            points = mock_storage.get(collection_name, [])
            return (points, None)

        def mock_get_collection(collection_name):
            m = MagicMock()
            m.points_count = len(mock_storage.get(collection_name, []))
            return m

        def mock_query_points(collection_name, query, **kwargs):
            points = mock_storage.get(collection_name, [])
            res = MagicMock()
            if points:
                # Simula retorno do primeiro ponto com score alto usando ScoredPoint mockado
                scored_point = MagicMock()
                scored_point.id = points[0].id
                scored_point.payload = points[0].payload
                scored_point.score = 0.9
                res.points = [scored_point]
            else:
                res.points = []
            return res

        mock_client.upsert.side_effect = mock_upsert
        mock_client.scroll.side_effect = mock_scroll
        mock_client.get_collection.side_effect = mock_get_collection
        mock_client.get_collections.return_value = MagicMock(collections=[])
        mock_client.query_points.side_effect = mock_query_points

        return mock_client

    return QdrantClient(host=settings.QDRANT_HOST, port=settings.QDRANT_PORT)


@pytest.fixture
def managed_collection(qdrant_client_fixture):
    """
    Fixture que garante a deleção da coleção após o teste (Teardown).
    """
    collections_to_delete = []

    def _factory(name):
        collections_to_delete.append(name)
        return name

    yield _factory

    if not IS_CI:  # Não precisamos limpar no mock
        for name in collections_to_delete:
            try:
                logger.info("cleaning_up_collection", collection_name=name)
                qdrant_client_fixture.delete_collection(name)
            except Exception as e:
                logger.warning("failed_to_cleanup_collection", collection_name=name, error=str(e))


@pytest.fixture
def pipeline_components(seaweedfs_loader, qdrant_client_fixture, fake_embedder):
    """Todos os componentes da pipeline usando instâncias reais."""
    indexer = QdrantIndexer()
    indexer.client = qdrant_client_fixture
    return {
        "loader": seaweedfs_loader,
        "chunker": SemanticChunker(chunk_size=100, chunk_overlap=0),
        "embedder": fake_embedder if IS_CI else Embedder(model_name="paraphrase-multilingual-MiniLM-L12-v2"),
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


# ─────────────────────────────────────────────────────────────────────
# ETL → RAG integration fixtures
# ─────────────────────────────────────────────────────────────────────


@pytest.fixture
def etl_state_fixture():
    """Canonical post-ETL state dict with persons + raw_payload.

    Mirrors the shape produced by ``etl_tasks.load`` that
    ``trigger_rag_ingestion`` and the adapter receive.
    """
    return {
        "search_id": 1,
        "inquiry_id": 1,
        "source": "instagram",
        "source_url": "https://instagram.example/@fulano/p/1",
        "scraped_at": "2026-04-20T12:00:00+00:00",
        "raw_payload": {
            "title": "Post de Fulano",
            "text": "João Silva se reuniu com Maria Souza na sede da Empresa X em Brasília.",
            "username": "fulano",
            "profile": "https://instagram.example/@fulano",
        },
        "persons": [
            {
                "full_name": "João Silva",
                "name_dedup_key": "joao silva",
                "aliases": ["JS"],
                "phones": ["+5561987654321"],
                "emails": ["joao@example.com"],
                "addresses": ["SQN 123 Brasília"],
                "extras": {"organizations": ["Empresa X"]},
            }
        ],
    }


class _FakeEmbeddingModel:
    """Deterministic embedding model for tests — no download required."""

    def __init__(self, vector_size: int = 8):
        self._vector_size = vector_size

    def encode(self, texts, show_progress_bar=False):
        import numpy as np

        single_input = isinstance(texts, str)
        if isinstance(texts, str):
            texts = [texts]
        vectors = []
        for text in texts:
            # Deterministic: hash the text to produce reproducible floats
            import hashlib

            digest = hashlib.sha256(text.encode("utf-8")).digest()
            vec = [float(b) / 255.0 for b in digest[: self._vector_size]]
            vectors.append(vec)
        if single_input:
            return np.array(vectors[0], dtype=np.float32)
        return np.array(vectors, dtype=np.float32)

    def get_embedding_dimension(self):
        return self._vector_size


class FakeEmbedder:
    """Drop-in replacement for src.rag.services.ingestion.embedder.Embedder."""

    def __init__(self, vector_size: int = 8):
        self.model = _FakeEmbeddingModel(vector_size)

    @property
    def vector_size(self):
        return self.model.get_embedding_dimension()

    def generate_embeddings(self, chunks):
        if not chunks:
            return []
        try:
            texts = [chunk.get("rag_text") or chunk["text"] for chunk in chunks]
            embeddings = self.model.encode(texts)
            for i, chunk in enumerate(chunks):
                chunk["embedding"] = embeddings[i].tolist()
            return chunks
        except Exception as e:
            logger.error("error_generating_embeddings", error=str(e))
            return []


@pytest.fixture
def fake_embedder():
    """Embedder with deterministic vectors (no model download)."""
    return FakeEmbedder(vector_size=8)


@pytest.fixture
def inmemory_qdrant_client():
    """Qdrant client using in-memory storage — no external service."""
    return QdrantClient(":memory:")


@pytest.fixture
def test_nlp_with_entity_ruler():
    """spaCy blank('pt') with entity_ruler for deterministic NER."""
    import spacy

    nlp = spacy.blank("pt")
    ruler = nlp.add_pipe("entity_ruler")
    ruler.add_patterns(
        [
            {"label": "PER", "pattern": [{"LOWER": "joão"}, {"LOWER": "silva"}]},
            {"label": "PER", "pattern": [{"LOWER": "maria"}, {"LOWER": "souza"}]},
            {"label": "PER", "pattern": [{"LOWER": "pedro"}, {"LOWER": "costa"}]},
            {"label": "PER", "pattern": [{"LOWER": "ana"}, {"LOWER": "beatriz"}]},
            {"label": "ORG", "pattern": [{"LOWER": "empresa"}, {"TEXT": "X"}]},
            {"label": "LOC", "pattern": [{"LOWER": "brasília"}]},
        ]
    )
    return nlp


@pytest.fixture
def etl_rag_pipeline_components(inmemory_qdrant_client, fake_embedder, test_nlp_with_entity_ruler):
    """All ETL→RAG pipeline components with in-memory deps."""
    from src.rag.services.extraction.ner_spacy import EntityExtractor
    from src.rag.services.ingestion.qdrant_indexer import QdrantIndexer

    indexer = QdrantIndexer()
    indexer.client = inmemory_qdrant_client

    return {
        "chunker": SemanticChunker(chunk_size=256, chunk_overlap=0),
        "extractor": EntityExtractor(nlp=test_nlp_with_entity_ruler),
        "embedder": fake_embedder,
        "indexer": indexer,
        "qdrant_client": inmemory_qdrant_client,
    }
