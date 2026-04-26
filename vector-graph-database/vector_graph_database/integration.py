from __future__ import annotations

import logging
from typing import Any

from .vector_db import VectorStore, text_to_vector

LOGGER = logging.getLogger(__name__)


class VectorGraphBridge:
    def __init__(self) -> None:
        self.vector_store = VectorStore()

    def ingest_items(self, aggregated_results: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        entities = []
        for item in aggregated_results:
            entity = self._extract_entity_text(item)
            if not entity:
                continue
            if entity not in entities:
                entities.append(entity)
                self.vector_store.add(entity, text_to_vector(entity))

        # Build simplified relationship model (no graph DB export)
        relationships = self._build_entity_relationships(entities)

        LOGGER.info("Ingested %d entities into vector bridge.", len(entities))
        return {"entities": entities, "relationships": relationships}

    def analyze_relationships(self, entities: list[str], context_docs: list[tuple[str, float]]) -> dict[str, Any]:
        """Analyze relationships using NER/RAG approach instead of graph DB."""
        relationships = {}
        for entity, score in context_docs:
            # Simple relationship inference based on co-occurrence and similarity
            if score > 0.5:  # Threshold for meaningful relationships
                relationships[entity] = {
                    "similarity_score": score,
                    "type": "inferred",
                    "confidence": min(score * 100, 95)  # Convert to percentage
                }
        return relationships

    def query_similar(self, text: str, top_k: int = 5) -> list[tuple[str, float]]:
        vector = text_to_vector(text)
        return self.vector_store.query(vector, top_k=top_k)

    def _build_entity_relationships(self, entities: list[str]) -> list[dict[str, Any]]:
        """Build simple entity relationships without graph database."""
        relationships = []
        for index, entity1 in enumerate(entities):
            for entity2 in entities[index + 1:]:
                # Simple co-occurrence relationship
                relationships.append({
                    "source": entity1,
                    "target": entity2,
                    "type": "coocorrencia",
                    "strength": 0.8  # Default strength for co-occurrence
                })
        return relationships

    def extract_entities(self, text: str) -> list[str]:
        """Simple entity extraction (placeholder for NER implementation)."""
        # This is a simplified version - real NER would be implemented here
        words = text.split()
        entities = []
        for word in words:
            if len(word) > 3 and word[0].isupper():  # Simple heuristic
                entities.append(word)
        return entities

    def _extract_entity_text(self, item: dict[str, Any]) -> str | None:
        for key in ("value", "title", "profile", "url"):
            if key in item and item[key]:
                return str(item[key])
        return None
