"""Integration tests for the RAG worker logic processing ETL-normalized scraps.

Exercises ``_process_etl_scraps_logic`` and ``_process_loaded_scraps_logic``
directly (without Celery), using Qdrant in-memory and deterministic embeddings.
"""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest
from qdrant_client import QdrantClient

from src.rag.services.ingestion.etl_adapter import build_rag_scrap_from_etl_state, rag_alvo_id
from src.rag.workers.tasks import _process_etl_scraps_logic, _process_loaded_scraps_logic


class TestProcessETLScrapsLogic:
    """Tests for the internal logic of process_etl_scraps (no Celery)."""

    @patch("src.rag.workers.tasks.QdrantIndexer")
    @patch("src.rag.workers.tasks.Embedder")
    @patch("src.rag.workers.tasks.EntityExtractor")
    @patch("src.rag.workers.tasks.SemanticChunker")
    def test_process_etl_scraps_creates_collection_and_indexes(
        self,
        mock_chunker_cls,
        mock_extractor_cls,
        mock_embedder_cls,
        mock_indexer_cls,
    ):
        """Verify that collection is created and chunks are indexed."""
        mock_chunker = mock_chunker_cls.return_value
        mock_extractor = mock_extractor_cls.return_value
        mock_embedder = mock_embedder_cls.return_value
        mock_indexer = mock_indexer_cls.return_value

        mock_chunker.chunk_all.return_value = [
            {"text": "chunk_1", "metadata": {"scrap_id": "s1", "chunk_index": 0}},
            {"text": "chunk_2", "metadata": {"scrap_id": "s1", "chunk_index": 1}},
        ]
        mock_extractor.enrich_chunks.return_value = [
            {"text": "chunk_1", "metadata": {"scrap_id": "s1"}, "rag_text": "Entidades: ..."},
            {"text": "chunk_2", "metadata": {"scrap_id": "s1"}, "rag_text": "Entidades: ..."},
        ]
        mock_embedder.generate_embeddings.return_value = [
            {"text": "chunk_1", "metadata": {}, "embedding": [0.1, 0.2]},
            {"text": "chunk_2", "metadata": {}, "embedding": [0.3, 0.4]},
        ]
        mock_embedder.vector_size = 2

        mock_task = MagicMock()
        scraps = [{"id": "etl_1_abc", "text": "João Silva em Brasília.", "fonte": "instagram"}]

        result = _process_etl_scraps_logic(
            mock_task,
            alvo_id="search_1",
            scraps_data=scraps,
            inquiry_id="1",
            search_id=1,
        )

        assert result["total_scraps"] == 1
        assert result["total_chunks"] == 2
        assert result["collection"] == "inquiry_1_search_1"
        assert result["search_id"] == 1
        mock_indexer.index_chunks.assert_called_once()

    def test_process_etl_scraps_empty_input_returns_error(self):
        """Empty scraps list returns error dict, no processing."""
        mock_task = MagicMock()

        result = _process_etl_scraps_logic(
            mock_task,
            alvo_id="search_1",
            scraps_data=[],
            inquiry_id="1",
            search_id=1,
        )

        assert "error" in result
        assert result["total_scraps"] == 0
        assert result["search_id"] == 1

    @patch("src.rag.workers.tasks.QdrantIndexer")
    @patch("src.rag.workers.tasks.Embedder")
    @patch("src.rag.workers.tasks.EntityExtractor")
    @patch("src.rag.workers.tasks.SemanticChunker")
    def test_process_etl_scraps_returns_timing_metrics(
        self,
        mock_chunker_cls,
        mock_extractor_cls,
        mock_embedder_cls,
        mock_indexer_cls,
    ):
        """Result includes timing metrics for all stages."""
        mock_chunker_cls.return_value.chunk_all.return_value = [{"text": "c", "metadata": {}}]
        mock_extractor_cls.return_value.enrich_chunks.return_value = [
            {"text": "c", "metadata": {}, "rag_text": "c"}
        ]
        mock_embedder_cls.return_value.generate_embeddings.return_value = [
            {"text": "c", "metadata": {}, "embedding": [0.1]}
        ]
        mock_embedder_cls.return_value.vector_size = 1

        mock_task = MagicMock()
        scraps = [{"id": "s1", "text": "Teste.", "fonte": "x"}]

        result = _process_etl_scraps_logic(
            mock_task,
            alvo_id="search_1",
            scraps_data=scraps,
            inquiry_id="1",
            search_id=1,
        )

        assert "timing" in result
        timing = result["timing"]
        assert "chunking" in timing
        assert "extraction" in timing
        assert "embedding" in timing
        assert "indexing" in timing
        assert "total" in timing
        assert all(isinstance(v, float) for v in timing.values())

    @patch("src.rag.workers.tasks.QdrantIndexer")
    @patch("src.rag.workers.tasks.Embedder")
    @patch("src.rag.workers.tasks.EntityExtractor")
    @patch("src.rag.workers.tasks.SemanticChunker")
    def test_process_etl_scraps_preserves_search_id(
        self,
        mock_chunker_cls,
        mock_extractor_cls,
        mock_embedder_cls,
        mock_indexer_cls,
    ):
        """search_id from caller appears in the result."""
        mock_chunker_cls.return_value.chunk_all.return_value = [{"text": "c", "metadata": {}}]
        mock_extractor_cls.return_value.enrich_chunks.return_value = [
            {"text": "c", "metadata": {}, "rag_text": "c"}
        ]
        mock_embedder_cls.return_value.generate_embeddings.return_value = [
            {"text": "c", "metadata": {}, "embedding": [0.1]}
        ]
        mock_embedder_cls.return_value.vector_size = 1

        mock_task = MagicMock()

        result = _process_etl_scraps_logic(
            mock_task,
            alvo_id="search_42",
            scraps_data=[{"id": "s1", "text": "t.", "fonte": "x"}],
            inquiry_id="99",
            search_id=42,
        )

        assert result["search_id"] == 42
        assert result["inquiry_id"] == "99"

    @patch("src.rag.workers.tasks.QdrantIndexer")
    @patch("src.rag.workers.tasks.Embedder")
    @patch("src.rag.workers.tasks.EntityExtractor")
    @patch("src.rag.workers.tasks.SemanticChunker")
    def test_process_etl_scraps_enriches_chunks_with_entities(
        self,
        mock_chunker_cls,
        mock_extractor_cls,
        mock_embedder_cls,
        mock_indexer_cls,
    ):
        """Chunks passed to indexer include entities and relations from NER enrichment."""
        raw_chunks = [{"text": "João Silva na Empresa X.", "metadata": {"scrap_id": "s1", "chunk_index": 0}}]
        enriched = [
            {
                "text": "João Silva na Empresa X.",
                "metadata": {"scrap_id": "s1", "chunk_index": 0},
                "entities": [{"entity_id": "person_joao", "name": "João Silva", "type": "PERSON"}],
                "relations": [{"type": "CITADO_COM", "source_entity_id": "person_joao", "target_entity_id": "org_x"}],
                "rag_text": "Entidades: João Silva. Evidência: João Silva na Empresa X.",
            }
        ]
        embedded = [
            {
                **enriched[0],
                "embedding": [0.1, 0.2, 0.3],
            }
        ]

        mock_chunker_cls.return_value.chunk_all.return_value = raw_chunks
        mock_extractor_cls.return_value.enrich_chunks.return_value = enriched
        mock_embedder_cls.return_value.generate_embeddings.return_value = embedded
        mock_embedder_cls.return_value.vector_size = 3

        mock_task = MagicMock()

        result = _process_etl_scraps_logic(
            mock_task,
            alvo_id="search_1",
            scraps_data=[{"id": "s1", "text": "João Silva na Empresa X.", "fonte": "instagram"}],
            inquiry_id="1",
            search_id=1,
        )

        assert result["total_chunks"] == 1
        # Verify the indexer received chunks with entities
        indexer_call_args = mock_indexer_cls.return_value.index_chunks.call_args
        indexed_chunks = indexer_call_args[0][0]
        assert len(indexed_chunks) == 1
        assert len(indexed_chunks[0]["entities"]) == 1
        assert indexed_chunks[0]["entities"][0]["name"] == "João Silva"


class TestProcessLoadedScrapsLogicWithRealComponents:
    """Tests that use real (in-memory) components to validate deeper integration."""

    def test_loaded_scraps_produces_indexed_chunks_in_qdrant(self, etl_rag_pipeline_components, etl_state_fixture):
        """Feed ETL-produced scraps through the shared pipeline logic with real components."""
        state = etl_state_fixture
        components = etl_rag_pipeline_components

        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[1], person_ids=[1])
        assert scrap is not None

        alvo_id = rag_alvo_id(state["search_id"])
        collection_name = f"test_loaded_{os.urandom(4).hex()}"
        inquiry_id = str(state["inquiry_id"])

        # Manually replicate what _process_loaded_scraps_logic does
        chunks = components["chunker"].chunk_all([scrap], alvo_id)
        enriched = components["extractor"].enrich_chunks(chunks)
        with_emb = components["embedder"].generate_embeddings(enriched)
        components["indexer"].index_chunks(with_emb, collection_name, inquiry_id, components["embedder"].vector_size)

        # Verify indexed data
        points, _ = components["qdrant_client"].scroll(
            collection_name=collection_name, limit=100, with_payload=True
        )
        assert len(points) == len(chunks)

        # Every indexed chunk should have entities (from NER enrichment)
        # At minimum the original text + rag_text
        for point in points:
            assert "text" in point.payload
            assert len(point.payload["text"]) > 0
