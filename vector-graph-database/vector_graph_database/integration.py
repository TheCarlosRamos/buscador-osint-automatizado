from __future__ import annotations

import logging
from typing import Any

from .graph_db import Neo4jGraphStore
from .vector_db import VectorStore, text_to_vector

LOGGER = logging.getLogger(__name__)


class VectorGraphBridge:
    def __init__(self, neo4j_uri: str | None = None, neo4j_user: str | None = None, neo4j_password: str | None = None) -> None:
        self.vector_store = VectorStore()
        self.graph_store = Neo4jGraphStore(uri=neo4j_uri, user=neo4j_user, password=neo4j_password)

    def ingest_items(self, aggregated_results: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        entities = []
        for item in aggregated_results:
            entity = self._extract_entity_text(item)
            if not entity:
                continue
            if entity not in entities:
                entities.append(entity)
                self.vector_store.add(entity, text_to_vector(entity))

        graph = {
            "nodes": [{"id": entity} for entity in entities],
            "edges": self._build_cooccurrence_edges(entities),
        }

        LOGGER.info("Ingested %d entities into vector graph bridge.", len(entities))
        return graph

    def export_graph(self, graph: dict[str, list[dict[str, Any]]]) -> None:
        try:
            self.graph_store.export(graph)
        except Exception as exc:
            LOGGER.warning("Graph export failed: %s", exc)

    def query_similar(self, text: str, top_k: int = 5) -> list[tuple[str, float]]:
        vector = text_to_vector(text)
        return self.vector_store.query(vector, top_k=top_k)

    def _build_cooccurrence_edges(self, entities: list[str]) -> list[dict[str, str]]:
        edges = []
        for index, source in enumerate(entities):
            for target in entities[index + 1 :]:
                edges.append({"source": source, "target": target, "type": "coocorrencia"})
        return edges

    def _extract_entity_text(self, item: dict[str, Any]) -> str | None:
        for key in ("value", "title", "profile", "url"):
            if key in item and item[key]:
                return str(item[key])
        return None
