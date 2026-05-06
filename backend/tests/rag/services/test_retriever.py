from types import SimpleNamespace

from qdrant_client import QdrantClient
from qdrant_client.http import models

from src.rag.services.rag.retriever import QdrantEntityRetriever


class FakeEmbeddingModel:
    def encode(self, text: str):
        base = float(len(text))
        return SimpleNamespace(tolist=lambda: [base, base / 10, 1.0])


def seed_collection(client: QdrantClient, collection_name: str) -> None:
    client.create_collection(
        collection_name=collection_name,
        vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE),
    )
    client.upsert(
        collection_name=collection_name,
        points=[
            models.PointStruct(
                id=1,
                vector=[12.0, 1.2, 1.0],
                payload={
                    "text": "João Silva, vulgo Alemão, apareceu em relatório.",
                    "alvo_id": "alvo_123",
                    "fonte": "instagram",
                    "data_criacao": "2024-04-20",
                    "scrap_id": "scrap_1",
                    "chunk_index": 0,
                },
            ),
            models.PointStruct(
                id=2,
                vector=[12.0, 1.2, 1.0],
                payload={
                    "text": "Empresa X foi citada junto de João Silva.",
                    "alvo_id": "alvo_123",
                    "fonte": "instagram",
                    "data_criacao": "2024-04-20",
                    "scrap_id": "scrap_1",
                    "chunk_index": 1,
                },
            ),
            models.PointStruct(
                id=3,
                vector=[8.0, 0.8, 1.0],
                payload={
                    "text": "Outro alvo sem relação.",
                    "alvo_id": "alvo_999",
                    "fonte": "jusbrasil",
                    "data_criacao": "2024-03-01",
                    "scrap_id": "scrap_2",
                    "chunk_index": 0,
                },
            ),
        ],
    )


def test_search_by_entity_returns_filtered_context():
    client = QdrantClient(":memory:")
    collection_name = "entities"
    seed_collection(client, collection_name)

    retriever = QdrantEntityRetriever(embedder=SimpleNamespace(model=FakeEmbeddingModel()), client=client)
    results = retriever.search_by_entity(
        entity_text="João Silva",
        collection_name=collection_name,
        limit=1,
        context_window=1,
        alvo_id="alvo_123",
        fonte="instagram",
        data_criacao="2024-04-20",
    )

    assert len(results) == 1
    result = results[0]
    assert result["metadata"]["alvo_id"] == "alvo_123"
    assert result["metadata"]["fonte"] == "instagram"
    assert len(result["contexto"]) == 2
    assert [item["chunk_index"] for item in result["contexto"]] == [0, 1]


def test_search_by_entity_without_matching_filter_returns_empty():
    client = QdrantClient(":memory:")
    collection_name = "entities_empty"
    seed_collection(client, collection_name)

    retriever = QdrantEntityRetriever(embedder=SimpleNamespace(model=FakeEmbeddingModel()), client=client)
    results = retriever.search_by_entity(
        entity_text="João Silva",
        collection_name=collection_name,
        alvo_id="alvo_404",
    )

    assert results == []
