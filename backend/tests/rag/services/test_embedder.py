from unittest.mock import MagicMock, patch

import numpy as np

from src.rag.services.ingestion.embedder import Embedder


@patch("src.rag.services.ingestion.embedder.SentenceTransformer")
def test_generate_embeddings(mock_transformer):
    # Mocking the model and its encode method
    mock_model = MagicMock()
    # Assume dimension 384
    mock_model.encode.return_value = np.random.rand(2, 384)
    mock_transformer.return_value = mock_model

    embedder = Embedder(model_name="mock-model")
    chunks = [
        {"text": "Hello world", "metadata": {}},
        {"text": "Goodbye world", "metadata": {}},
    ]

    result = embedder.generate_embeddings(chunks)

    assert len(result) == 2
    assert "embedding" in result[0]
    assert len(result[0]["embedding"]) == 384
    mock_model.encode.assert_called_once()


@patch("src.rag.services.ingestion.embedder.SentenceTransformer")
def test_generate_embeddings_prefers_rag_text(mock_transformer):
    mock_model = MagicMock()
    mock_model.encode.return_value = np.random.rand(1, 384)
    mock_transformer.return_value = mock_model

    embedder = Embedder(model_name="mock-model")
    chunks = [{"text": "texto original", "rag_text": "texto enriquecido", "metadata": {}}]

    embedder.generate_embeddings(chunks)

    mock_model.encode.assert_called_once_with(["texto enriquecido"], show_progress_bar=False)


@patch("src.rag.services.ingestion.embedder.SentenceTransformer")
def test_embedder_vector_size(mock_transformer):
    mock_model = MagicMock()
    mock_model.get_embedding_dimension.return_value = 768
    mock_transformer.return_value = mock_model

    embedder = Embedder()
    assert embedder.vector_size == 768


@patch("src.rag.services.ingestion.embedder.SentenceTransformer")
def test_generate_embeddings_empty(mock_transformer):
    mock_model = MagicMock()
    mock_transformer.return_value = mock_model

    embedder = Embedder(model_name="mock")
    result = embedder.generate_embeddings([])
    assert result == []


@patch("src.rag.services.ingestion.embedder.SentenceTransformer")
def test_generate_embeddings_failure(mock_transformer):
    mock_model = MagicMock()
    mock_model.encode.side_effect = RuntimeError("CUDA out of memory")
    mock_transformer.return_value = mock_model

    embedder = Embedder(model_name="mock")
    chunks = [{"text": "test", "metadata": {}}]
    result = embedder.generate_embeddings(chunks)
    assert result == []  # Should return empty list on failure


@patch("src.rag.services.ingestion.embedder.SentenceTransformer")
def test_fallback_model(mock_transformer):
    # First call fails (invalid model), second call (fallback) succeeds
    mock_transformer.side_effect = [Exception("Model not found"), MagicMock()]

    Embedder(model_name="invalid-model")
    # Verify fallback was tried
    assert mock_transformer.call_count == 2
    # Check that fallback model name was used in the second call
    assert "all-MiniLM-L6-v2" in str(mock_transformer.call_args_list[1])
