from __future__ import annotations

import logging
import os
from typing import Any

try:
    from neo4j import GraphDatabase
except ImportError:  # pragma: no cover
    GraphDatabase = None

LOGGER = logging.getLogger(__name__)


class Neo4jGraphStore:
    def __init__(self, uri: str | None = None, user: str | None = None, password: str | None = None):
        self.uri = uri or os.getenv("NEO4J_URI", "bolt://neo4j:7687")
        self.user = user or os.getenv("NEO4J_USER", "neo4j")
        self.password = password or os.getenv("NEO4J_PASSWORD", "osint123")
        self.driver = None
        if GraphDatabase is not None:
            self.driver = GraphDatabase.driver(self.uri, auth=(self.user, self.password))
        else:
            LOGGER.warning("Neo4j driver not installed, graph export will be skipped.")

    def close(self) -> None:
        if self.driver is not None:
            self.driver.close()

    def export(self, graph: dict[str, list[dict[str, Any]]]) -> None:
        if self.driver is None:
            LOGGER.warning("Skipping graph export because Neo4j driver is unavailable.")
            return

        with self.driver.session() as session:
            for node in graph.get("nodes", []):
                session.run("MERGE (n:Entidade {id:$id})", id=node["id"])

            for edge in graph.get("edges", []):
                session.run(
                    "MATCH (a:Entidade {id:$s}),(b:Entidade {id:$t}) MERGE (a)-[:RELACIONADO]->(b)",
                    s=edge["source"],
                    t=edge["target"],
                )

        LOGGER.info("Graph export completed to Neo4j.")
