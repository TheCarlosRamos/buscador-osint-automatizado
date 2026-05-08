"""Integration tests: ETL state → adapter → chunker → NER → embedder → Qdrant → retriever.

Exercises the full ETL→RAG pipeline without external services:
- Qdrant in-memory (:memory:)
- spaCy blank("pt") with entity_ruler
- Deterministic fake embeddings (SHA-256 based)
"""

from __future__ import annotations

import os

import pytest
from qdrant_client.http import models

from src.rag.services.ingestion.etl_adapter import build_rag_scrap_from_etl_state, rag_alvo_id
from src.rag.services.rag.retriever import QdrantEntityRetriever


class TestETLToRAGFullFlow:
    """End-to-end integration: ETL state → RAG vector store → retrieval."""

    def test_etl_to_rag_full_flow(self, etl_state_fixture, etl_rag_pipeline_components):
        """Complete flow: ETL state → adapter → chunk → enrich → embed → index.

        Validates that all Qdrant points contain correct metadata after the
        full pipeline runs.
        """
        state = etl_state_fixture
        components = etl_rag_pipeline_components
        chunker = components["chunker"]
        extractor = components["extractor"]
        embedder = components["embedder"]
        indexer = components["indexer"]
        client = components["qdrant_client"]

        # 1. Adapter: ETL state → RAG scrap
        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[1], person_ids=[1])
        assert scrap is not None

        alvo_id = rag_alvo_id(state["search_id"])
        collection_name = f"inquiry_{state['inquiry_id']}_{alvo_id}"
        inquiry_id = str(state["inquiry_id"])

        # 2. Chunking
        chunks = chunker.chunk_all([scrap], alvo_id)
        assert len(chunks) >= 1

        # 3. NER enrichment
        enriched = extractor.enrich_chunks(chunks)
        assert len(enriched) == len(chunks)

        # 4. Embedding
        with_embeddings = embedder.generate_embeddings(enriched)
        assert all("embedding" in c for c in with_embeddings)
        assert len(with_embeddings[0]["embedding"]) == embedder.vector_size

        # 5. Indexing
        indexer.index_chunks(with_embeddings, collection_name, inquiry_id, embedder.vector_size)

        # 6. Validate Qdrant state
        points, _ = client.scroll(collection_name=collection_name, limit=100, with_payload=True)
        assert len(points) == len(with_embeddings)

        for point in points:
            assert point.payload["inquiry_id"] == inquiry_id
            assert point.payload["alvo_id"] == alvo_id
            assert "text" in point.payload
            assert len(point.payload["text"]) > 0
            assert point.payload["fonte"] == "instagram"

    def test_etl_to_rag_multiple_persons(self, etl_rag_pipeline_components):
        """Multiple persons generate person lines that appear in chunked/indexed text."""
        state = {
            "search_id": 2,
            "inquiry_id": 2,
            "source": "jusbrasil",
            "source_url": "https://example.com/jusbrasil/1",
            "scraped_at": "2026-04-20T12:00:00",
            "raw_payload": {"text": "Processo judicial."},
            "persons": [
                {
                    "full_name": "João Silva",
                    "phones": ["+5561987654321"],
                    "emails": ["joao@example.com"],
                },
                {
                    "full_name": "Maria Souza",
                    "phones": ["+5561912345678"],
                    "emails": ["maria@example.com"],
                },
            ],
        }
        components = etl_rag_pipeline_components
        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[1, 2])
        assert scrap is not None
        assert "name=João Silva" in scrap["text"]
        assert "name=Maria Souza" in scrap["text"]

        alvo_id = rag_alvo_id(state["search_id"])
        collection_name = f"test_multi_persons_{os.urandom(4).hex()}"

        chunks = components["chunker"].chunk_all([scrap], alvo_id)
        enriched = components["extractor"].enrich_chunks(chunks)
        with_emb = components["embedder"].generate_embeddings(enriched)
        components["indexer"].index_chunks(with_emb, collection_name, "2", components["embedder"].vector_size)

        points, _ = components["qdrant_client"].scroll(
            collection_name=collection_name, limit=100, with_payload=True
        )
        assert len(points) >= 1
        all_text = " ".join(p.payload["text"] for p in points)
        assert "João Silva" in all_text or "name=João Silva" in all_text

    def test_etl_to_rag_lgpd_filtering(self, etl_rag_pipeline_components):
        """CPF/CNPJ in raw_payload MUST NOT appear in indexed Qdrant text."""
        state = {
            "search_id": 3,
            "inquiry_id": 3,
            "source": "dodf",
            "source_url": "https://example.com/dodf/1",
            "scraped_at": "2026-04-20T12:00:00",
            "raw_payload": {
                "name": "Ana Beatriz",
                "cpf": "12345678909",
                "cnpj": "12345678000199",
                "text": "Resultado da consulta.",
            },
            "persons": [{"full_name": "Ana Beatriz"}],
        }
        components = etl_rag_pipeline_components

        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])
        assert scrap is not None
        assert "12345678909" not in scrap["text"]
        assert "12345678000199" not in scrap["text"]

        alvo_id = rag_alvo_id(state["search_id"])
        collection_name = f"test_lgpd_{os.urandom(4).hex()}"

        chunks = components["chunker"].chunk_all([scrap], alvo_id)
        enriched = components["extractor"].enrich_chunks(chunks)
        with_emb = components["embedder"].generate_embeddings(enriched)
        components["indexer"].index_chunks(with_emb, collection_name, "3", components["embedder"].vector_size)

        points, _ = components["qdrant_client"].scroll(
            collection_name=collection_name, limit=100, with_payload=True
        )
        for point in points:
            assert "12345678909" not in point.payload["text"]
            assert "12345678000199" not in point.payload["text"]

    def test_etl_to_rag_lgpd_freetext_scrubbing(self, etl_rag_pipeline_components):
        """CPF/CNPJ embedded inside text values MUST be redacted in Qdrant.

        This covers the gap where a scraper returns
        ``{"text": "CPF 123.456.789-00 do servidor"}`` — the *key* is 'text'
        (a valid RAG text key), but the *value* contains a sensitive pattern
        that the key-based filter alone would miss.
        """
        state = {
            "search_id": 30,
            "inquiry_id": 30,
            "source": "dodf",
            "source_url": "https://example.com/dodf/2",
            "scraped_at": "2026-04-20T12:00:00",
            "raw_payload": {
                "text": "Servidor João com CPF 123.456.789-00 e CNPJ 12.345.678/0001-99.",
                "name": "João Silva",
            },
            "persons": [],
        }
        components = etl_rag_pipeline_components

        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])
        assert scrap is not None
        # Adapter-level check
        assert "123.456.789-00" not in scrap["text"]
        assert "12.345.678/0001-99" not in scrap["text"]
        assert "[REDACTED]" in scrap["text"]

        alvo_id = rag_alvo_id(state["search_id"])
        collection_name = f"test_lgpd_freetext_{os.urandom(4).hex()}"

        chunks = components["chunker"].chunk_all([scrap], alvo_id)
        enriched = components["extractor"].enrich_chunks(chunks)
        with_emb = components["embedder"].generate_embeddings(enriched)
        components["indexer"].index_chunks(with_emb, collection_name, "30", components["embedder"].vector_size)

        points, _ = components["qdrant_client"].scroll(
            collection_name=collection_name, limit=100, with_payload=True
        )
        for point in points:
            assert "123.456.789-00" not in point.payload["text"]
            assert "12.345.678/0001-99" not in point.payload["text"]
            assert "João" in point.payload["text"]  # Safe content preserved

    def test_etl_to_rag_empty_persons_with_text(self, etl_rag_pipeline_components):
        """Empty persons list but raw_payload has text → still generates scrap and indexes."""
        state = {
            "search_id": 4,
            "inquiry_id": 4,
            "source": "diario_oficial",
            "source_url": "https://example.com/diario/1",
            "scraped_at": "2026-04-20T12:00:00",
            "raw_payload": {"title": "Portaria n. 123", "text": "Nomeação de servidor público."},
            "persons": [],
        }
        components = etl_rag_pipeline_components

        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])
        assert scrap is not None
        assert "title: Portaria n. 123" in scrap["text"]

        alvo_id = rag_alvo_id(state["search_id"])
        collection_name = f"test_empty_persons_{os.urandom(4).hex()}"

        chunks = components["chunker"].chunk_all([scrap], alvo_id)
        assert len(chunks) >= 1

        enriched = components["extractor"].enrich_chunks(chunks)
        with_emb = components["embedder"].generate_embeddings(enriched)
        components["indexer"].index_chunks(with_emb, collection_name, "4", components["embedder"].vector_size)

        points, _ = components["qdrant_client"].scroll(
            collection_name=collection_name, limit=100, with_payload=True
        )
        assert len(points) >= 1

    def test_etl_to_rag_idempotent_scrap_id(self):
        """Reprocessing the same ETL state produces the same scrap_id."""
        state = {
            "search_id": 5,
            "source": "instagram",
            "source_url": "https://example.com/p/1",
            "scraped_at": "2026-01-01T00:00:00",
            "raw_payload": {"text": "Some post content."},
            "persons": [{"full_name": "Fulano de Tal"}],
        }

        scrap_a = build_rag_scrap_from_etl_state(state, evidence_ids=[1], person_ids=[1])
        scrap_b = build_rag_scrap_from_etl_state(state, evidence_ids=[1], person_ids=[1])

        assert scrap_a is not None
        assert scrap_b is not None
        assert scrap_a["id"] == scrap_b["id"]
        assert scrap_a["text"] == scrap_b["text"]

    def test_etl_to_rag_social_media_metadata(self, etl_rag_pipeline_components):
        """Instagram source with username/handle preserves metadata in Qdrant."""
        state = {
            "search_id": 6,
            "inquiry_id": 6,
            "source": "instagram",
            "source_url": "https://instagram.com/@fulano/p/42",
            "scraped_at": "2026-04-20T12:00:00",
            "raw_payload": {
                "text": "Post público de Fulano.",
                "username": "fulano_oficial",
                "handle": "@fulano_oficial",
            },
            "persons": [],
        }
        components = etl_rag_pipeline_components

        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])
        assert scrap is not None

        alvo_id = rag_alvo_id(state["search_id"])
        collection_name = f"test_social_{os.urandom(4).hex()}"

        chunks = components["chunker"].chunk_all([scrap], alvo_id)
        enriched = components["extractor"].enrich_chunks(chunks)
        with_emb = components["embedder"].generate_embeddings(enriched)
        components["indexer"].index_chunks(with_emb, collection_name, "6", components["embedder"].vector_size)

        points, _ = components["qdrant_client"].scroll(
            collection_name=collection_name, limit=100, with_payload=True
        )
        assert len(points) >= 1
        metadata = points[0].payload.get("metadata", {})
        assert metadata.get("fonte") == "instagram"
        assert metadata.get("source_type") == "rede_social"

    def test_etl_to_rag_multi_source_types(self, etl_rag_pipeline_components):
        """Scraps from different sources produce correct source_types."""
        sources = [
            ("instagram", "rede_social"),
            ("jusbrasil", "processo"),
            ("diario_oficial", "cadastro"),
        ]
        components = etl_rag_pipeline_components

        for fonte, expected_type in sources:
            state = {
                "search_id": 10,
                "inquiry_id": 10,
                "source": fonte,
                "source_url": f"https://example.com/{fonte}/1",
                "scraped_at": "2026-04-20T12:00:00",
                "raw_payload": {"text": f"Conteúdo de {fonte}."},
                "persons": [],
            }
            scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])
            assert scrap is not None

            alvo_id = rag_alvo_id(state["search_id"])
            collection_name = f"test_source_{fonte}_{os.urandom(4).hex()}"

            chunks = components["chunker"].chunk_all([scrap], alvo_id)
            assert len(chunks) >= 1
            # The chunker maps fonte → source_type via SOURCE_TYPE_BY_FONTE
            for chunk in chunks:
                assert chunk["metadata"]["source_type"] == expected_type

    def test_etl_to_rag_large_text_multi_chunk(self, etl_rag_pipeline_components):
        """Large text produces multiple chunks, all indexed with consistent metadata."""
        long_text = "João Silva e Maria Souza discutiram o caso na Empresa X. " * 50
        state = {
            "search_id": 11,
            "inquiry_id": 11,
            "source": "jusbrasil",
            "source_url": "https://example.com/jusbrasil/long",
            "scraped_at": "2026-04-20T12:00:00",
            "raw_payload": {"text": long_text},
            "persons": [],
        }
        components = etl_rag_pipeline_components

        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])
        assert scrap is not None

        alvo_id = rag_alvo_id(state["search_id"])
        collection_name = f"test_multichunk_{os.urandom(4).hex()}"

        chunks = components["chunker"].chunk_all([scrap], alvo_id)
        assert len(chunks) > 1  # Text should produce multiple chunks with chunk_size=256

        enriched = components["extractor"].enrich_chunks(chunks)
        with_emb = components["embedder"].generate_embeddings(enriched)
        components["indexer"].index_chunks(with_emb, collection_name, "11", components["embedder"].vector_size)

        points, _ = components["qdrant_client"].scroll(
            collection_name=collection_name, limit=100, with_payload=True
        )
        assert len(points) == len(chunks)
        scrap_ids = {p.payload.get("scrap_id") for p in points}
        assert len(scrap_ids) == 1  # All chunks share the same scrap_id


class TestETLToRAGRetrieval:
    """Validates semantic search on ETL-ingested data."""

    def test_etl_to_rag_retrieval_after_ingestion(self, etl_state_fixture, etl_rag_pipeline_components):
        """After full pipeline, entity-based retrieval returns relevant chunks."""
        state = etl_state_fixture
        components = etl_rag_pipeline_components
        embedder = components["embedder"]

        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[1], person_ids=[1])
        assert scrap is not None

        alvo_id = rag_alvo_id(state["search_id"])
        collection_name = f"test_retrieval_{os.urandom(4).hex()}"
        inquiry_id = str(state["inquiry_id"])

        chunks = components["chunker"].chunk_all([scrap], alvo_id)
        enriched = components["extractor"].enrich_chunks(chunks)
        with_emb = embedder.generate_embeddings(enriched)
        components["indexer"].index_chunks(with_emb, collection_name, inquiry_id, embedder.vector_size)

        # Create retriever with same fake embedder
        retriever = QdrantEntityRetriever(embedder=embedder, client=components["qdrant_client"])

        results = retriever.search_by_entity(
            entity_text="João Silva Empresa X Brasília",
            collection_name=collection_name,
            alvo_id=alvo_id,
            limit=5,
        )

        assert len(results) >= 1
        assert results[0]["text"] is not None
        assert len(results[0]["text"]) > 0
        assert results[0]["metadata"]["alvo_id"] == alvo_id
