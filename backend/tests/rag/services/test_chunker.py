from src.rag.services.ingestion.chunker import SemanticChunker


def test_chunk_scrap():
    chunker = SemanticChunker(chunk_size=100, chunk_overlap=20)
    scrap_data = {
        "text": (
            "This is a long text that should be chunked into multiple pieces. "
            "It needs to be long enough to exceed the chunk size."
        ),
        "fonte": "test_source",
        "data": "2024-04-20",
    }
    alvo_id = "target_123"
    scrap_id = "scrap_456"

    chunks = chunker.chunk_scrap(scrap_data, alvo_id, scrap_id)

    assert len(chunks) > 1
    assert chunks[0]["metadata"]["alvo_id"] == alvo_id
    assert chunks[0]["metadata"]["scrap_id"] == scrap_id
    assert chunks[0]["metadata"]["fonte"] == "test_source"
    assert chunks[0]["chunk_id"] == "scrap_456_chunk_000"
    assert chunks[0]["source_id"] == scrap_id
    assert chunks[0]["source_type"] == "noticia"
    assert chunks[0]["entities"] == []
    assert chunks[0]["relations"] == []
    assert chunks[0]["rag_text"] == chunks[0]["text"]
    assert chunks[0]["metadata"]["ingestion_date"]
    assert "text" in chunks[0]


def test_chunk_all():
    chunker = SemanticChunker(chunk_size=100, chunk_overlap=20)
    scraps = [{"text": "Text one", "id": "1"}, {"text": "Text two", "id": "2"}]
    chunks = chunker.chunk_all(scraps, "target_123")
    assert len(chunks) == 2
    assert chunks[0]["metadata"]["scrap_id"] == "1"
    assert chunks[1]["metadata"]["scrap_id"] == "2"


def test_chunker_default_settings():
    from src.rag.config import settings

    chunker = SemanticChunker()
    assert chunker.text_splitter._chunk_size == settings.CHUNK_SIZE
    assert chunker.text_splitter._chunk_overlap == settings.CHUNK_OVERLAP


def test_chunk_scrap_no_text():
    chunker = SemanticChunker(chunk_size=100, chunk_overlap=0)
    scrap_data = {"fonte": "test", "data": "2024-04-20"}
    chunks = chunker.chunk_scrap(scrap_data, "target", "scrap")
    assert chunks == []


def test_chunk_scrap_alternate_fields():
    chunker = SemanticChunker(chunk_size=50, chunk_overlap=0)
    scrap_content = {"content": "Texto no campo content", "fonte": "test"}
    chunks = chunker.chunk_scrap(scrap_content, "t", "s")
    assert len(chunks) > 0

    scrap_raw = {"raw_text": "Texto no campo raw_text", "fonte": "test"}
    chunks = chunker.chunk_scrap(scrap_raw, "t", "s")
    assert len(chunks) > 0


def test_chunk_scrap_propagates_evidence_ids_to_metadata():
    """Issue #299 — evidence_ids must reach Qdrant metadata so post-scroll filtering works."""
    chunker = SemanticChunker(chunk_size=100, chunk_overlap=0)
    scrap = {
        "text": "Texto coletado com evidencias vinculadas ao alvo da investigacao.",
        "fonte": "dodf",
        "evidence_ids": [10, 23, 99],
    }

    chunks = chunker.chunk_scrap(scrap, "alvo_1", "scrap_abc")

    assert len(chunks) > 0
    assert chunks[0]["metadata"]["evidence_ids"] == [10, 23, 99]


def test_chunk_scrap_evidence_ids_defaults_to_empty_when_absent():
    chunker = SemanticChunker(chunk_size=100, chunk_overlap=0)
    scrap = {"text": "Texto sem campo evidence_ids.", "fonte": "dodf"}

    chunks = chunker.chunk_scrap(scrap, "alvo_1", "scrap_xyz")

    assert chunks[0]["metadata"]["evidence_ids"] == []
