from qdrant_client import QdrantClient

from src.services.ingestion.qdrant_indexer import QdrantIndexer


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
            "text": "Chunk 1",
            "metadata": {"alvo_id": "target_1", "scrap_id": "s1"},
            "embedding": [0.1, 0.2, 0.3],
        },
        {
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
    assert any(p["inquiry_id"] == inquiry_id for p in payloads)
