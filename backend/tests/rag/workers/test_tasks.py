from unittest.mock import MagicMock, patch

from src.rag.workers.tasks import _process_etl_scraps_logic, _process_scraps_logic


@patch("src.rag.workers.tasks.SeaweedFSLoader")
@patch("src.rag.workers.tasks.SemanticChunker")
@patch("src.rag.workers.tasks.EntityExtractor")
@patch("src.rag.workers.tasks.Embedder")
@patch("src.rag.workers.tasks.QdrantIndexer")
def test_process_scraps_task_success(
    mock_indexer_class,
    mock_embedder_class,
    mock_extractor_class,
    mock_chunker_class,
    mock_loader_class,
):
    mock_loader = mock_loader_class.return_value
    mock_chunker = mock_chunker_class.return_value
    mock_extractor = mock_extractor_class.return_value
    mock_embedder = mock_embedder_class.return_value
    mock_indexer = mock_indexer_class.return_value

    mock_loader.load_scraps.return_value = [{"text": "content"}]
    mock_chunker.chunk_all.return_value = [{"text": "chunk", "metadata": {}}]
    mock_extractor.enrich_chunks.return_value = [{"text": "chunk", "metadata": {}, "rag_text": "Entidades: ..."}]
    mock_embedder.generate_embeddings.return_value = [
        {"text": "chunk", "metadata": {}, "rag_text": "Entidades: ...", "embedding": [0.1]}
    ]
    mock_embedder.vector_size = 1

    mock_task = MagicMock()

    result = _process_scraps_logic(mock_task, "target_123", ["scrap_1"], "inq_456")

    mock_loader.load_scraps.assert_called_once_with(["scrap_1"])
    mock_chunker.chunk_all.assert_called_once()
    mock_extractor.enrich_chunks.assert_called_once()
    mock_embedder.generate_embeddings.assert_called_once()
    mock_indexer.index_chunks.assert_called_once()

    assert result["total_scraps"] == 1
    assert result["inquiry_id"] == "inq_456"
    assert "timing" in result


@patch("src.rag.workers.tasks.logger")
def test_process_scraps_empty_list(mock_logger):
    mock_task = MagicMock()
    result = _process_scraps_logic(mock_task, "target", [], "inquiry")

    assert "error" in result
    assert result["total_scraps"] == 0
    mock_logger.warning.assert_called()


@patch("src.rag.workers.tasks.SemanticChunker")
@patch("src.rag.workers.tasks.EntityExtractor")
@patch("src.rag.workers.tasks.Embedder")
@patch("src.rag.workers.tasks.QdrantIndexer")
def test_process_etl_scraps_task_success(
    mock_indexer_class,
    mock_embedder_class,
    mock_extractor_class,
    mock_chunker_class,
):
    mock_chunker = mock_chunker_class.return_value
    mock_extractor = mock_extractor_class.return_value
    mock_embedder = mock_embedder_class.return_value
    mock_indexer = mock_indexer_class.return_value

    mock_chunker.chunk_all.return_value = [{"text": "chunk", "metadata": {}}]
    mock_extractor.enrich_chunks.return_value = [{"text": "chunk", "metadata": {}, "rag_text": "Entidades: ..."}]
    mock_embedder.generate_embeddings.return_value = [
        {"text": "chunk", "metadata": {}, "rag_text": "Entidades: ...", "embedding": [0.1]}
    ]
    mock_embedder.vector_size = 1

    mock_task = MagicMock()
    scraps = [{"id": "etl_1", "text": "Ana Silva", "fonte": "wikipedia"}]

    result = _process_etl_scraps_logic(
        mock_task,
        alvo_id="search_1",
        scraps_data=scraps,
        inquiry_id="1",
        search_id=1,
    )

    mock_chunker.chunk_all.assert_called_once_with(scraps, "search_1")
    mock_extractor.enrich_chunks.assert_called_once()
    mock_embedder.generate_embeddings.assert_called_once()
    mock_indexer.index_chunks.assert_called_once()

    assert result["search_id"] == 1
    assert result["collection"] == "inquiry_1_search_1"
