from qdrant_client import QdrantClient

from src.rag.services.ingestion.qdrant_indexer import QdrantIndexer


def test_ensure_collection():
    client = QdrantClient(":memory:")
    indexer = QdrantIndexer()
    indexer.client = client  # Override with in-memory client

    collection_name = "test_collection"
    vector_size = 128

    indexer.ensure_collection(collection_name, vector_size)
    collections = client.get_collections().collections
    assert any(c.name == collection_name for c in collections)

    indexer.ensure_collection(collection_name, vector_size)
    assert any(c.name == collection_name for c in collections)


def test_index_chunks():
    client = QdrantClient(":memory:")
    indexer = QdrantIndexer()
    indexer.client = client

    collection_name = "test_index"
    inquiry_id = "inq_1"
    vector_size = 3

    chunks = [
        {
            "chunk_id": "s1_chunk_000",
            "source_id": "s1",
            "source_type": "rede_social",
            "text": "Chunk 1",
            "rag_text": "Entidades: João Silva. Evidência: Chunk 1",
            "entities": [{"entity_id": "person_joao_silva_001", "name": "João Silva", "type": "PERSON"}],
            "relations": [],
            "metadata": {"alvo_id": "target_1", "scrap_id": "s1", "data": "2024-04-20"},
            "embedding": [0.1, 0.2, 0.3],
        },
        {
            "chunk_id": "s2_chunk_000",
            "source_id": "s2",
            "source_type": "processo",
            "text": "Chunk 2",
            "metadata": {"alvo_id": "target_1", "scrap_id": "s2"},
            "embedding": [0.4, 0.5, 0.6],
        },
    ]

    indexer.index_chunks(chunks, collection_name, inquiry_id, vector_size)

    count = client.count(collection_name).count
    assert count == 2

    points, _ = client.scroll(collection_name=collection_name, limit=10, with_payload=True)
    assert len(points) == 2
    payloads = [p.payload for p in points]
    assert any(p["text"] == "Chunk 1" for p in payloads)
    assert any(p["rag_text"] == "Entidades: João Silva. Evidência: Chunk 1" for p in payloads)
    assert any(p["chunk_id"] == "s1_chunk_000" for p in payloads)
    assert any(p["source_type"] == "rede_social" for p in payloads)
    assert any(p["entities"] for p in payloads)
    assert any(p["inquiry_id"] == inquiry_id for p in payloads)


def test_index_chunks_preserves_points_across_inquiries():
    client = QdrantClient(":memory:")
    indexer = QdrantIndexer()
    indexer.client = client

    collection_name = "test_chain_of_custody"
    vector_size = 3
    chunks = [
        {
            "chunk_id": "s1_chunk_000",
            "source_id": "s1",
            "source_type": "rede_social",
            "text": "Chunk 1",
            "metadata": {"alvo_id": "target_1", "scrap_id": "s1", "chunk_index": 0},
            "embedding": [0.1, 0.2, 0.3],
        }
    ]

    indexer.index_chunks(chunks, collection_name, "inq_1", vector_size)
    indexer.index_chunks(chunks, collection_name, "inq_2", vector_size)

    points, _ = client.scroll(collection_name=collection_name, limit=10, with_payload=True)
    inquiry_ids = {p.payload["inquiry_id"] for p in points}

    assert len(points) == 2
    assert inquiry_ids == {"inq_1", "inq_2"}
