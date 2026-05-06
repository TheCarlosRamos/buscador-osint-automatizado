from types import SimpleNamespace

import spacy
from qdrant_client import QdrantClient
from qdrant_client.http import models

from src.rag.services.extraction.ner_spacy import EntityExtractor
from src.rag.services.rag.retriever import QdrantEntityRetriever


class FakeEmbeddingModel:
    def encode(self, text: str):
        size = float(len(text))
        return SimpleNamespace(tolist=lambda: [size, size / 10, 1.0])


def build_test_nlp():
    nlp = spacy.blank("pt")
    ruler = nlp.add_pipe("entity_ruler")
    ruler.add_patterns(
        [
            {"label": "PER", "pattern": [{"LOWER": "joão"}, {"LOWER": "silva"}]},
            {"label": "ORG", "pattern": [{"LOWER": "empresa"}, {"TEXT": "X"}]},
            {"label": "LOC", "pattern": [{"LOWER": "brasília"}]},
        ]
    )
    return nlp


def test_extraction_pipeline_end_to_end():
    client = QdrantClient(":memory:")
    collection_name = "pipeline_collection"
    client.create_collection(
        collection_name=collection_name,
        vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE),
    )

    chunks = [
        {
            "text": "João Silva, vulgo Alemão, se reuniu na Empresa X em Brasília com o grupo PCC.",
            "embedding": [10.0, 1.0, 1.0],
            "metadata": {
                "fonte": "instagram",
                "data": "2024-04-20",
                "data_criacao": "2024-04-20",
                "alvo_id": "alvo_123",
                "scrap_id": "scrap_1",
                "chunk_index": 0,
            },
        },
        {
            "text": "Empresa X manteve contato com João Silva.",
            "embedding": [10.0, 1.0, 1.0],
            "metadata": {
                "fonte": "instagram",
                "data": "2024-04-20",
                "data_criacao": "2024-04-20",
                "alvo_id": "alvo_123",
                "scrap_id": "scrap_1",
                "chunk_index": 1,
            },
        },
    ]

    client.upsert(
        collection_name=collection_name,
        points=[
            models.PointStruct(
                id=index + 1,
                vector=chunk["embedding"],
                payload={
                    "text": chunk["text"],
                    "fonte": chunk["metadata"]["fonte"],
                    "data_criacao": chunk["metadata"]["data_criacao"],
                    "alvo_id": chunk["metadata"]["alvo_id"],
                    "scrap_id": chunk["metadata"]["scrap_id"],
                    "chunk_index": chunk["metadata"]["chunk_index"],
                },
            )
            for index, chunk in enumerate(chunks)
        ],
    )

    extractor = EntityExtractor(nlp=build_test_nlp())
    extraction_result = extractor.extract_for_target("alvo_123", chunks)
    enriched_chunks = extractor.enrich_chunks(chunks)

    assert extraction_result["total_entidades"] >= 5
    faccao = next(entity for entity in extraction_result["entidades"] if entity["tipo"] == "faccao")
    assert faccao["texto"] == "PCC"
    assert enriched_chunks[0]["entities"]
    assert enriched_chunks[0]["relations"]
    assert "Entidades:" in enriched_chunks[0]["rag_text"]

    retriever = QdrantEntityRetriever(embedder=SimpleNamespace(model=FakeEmbeddingModel()), client=client)
    retrieved = retriever.search_by_entity(
        entity_text=faccao["texto"],
        collection_name=collection_name,
        alvo_id="alvo_123",
        fonte="instagram",
        data_criacao="2024-04-20",
        limit=1,
        context_window=1,
    )

    assert len(retrieved) == 1
    assert len(retrieved[0]["contexto"]) == 2
    assert retrieved[0]["metadata"]["scrap_id"] == "scrap_1"
