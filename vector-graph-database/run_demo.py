import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
if os.getenv("NEO4J_URI") is None:
    os.environ["NEO4J_URI"] = "bolt://localhost:7687"

from vector_graph_database.integration import VectorGraphBridge


def main() -> None:
    sample_results = [
        {"value": "João Silva", "source": "google"},
        {"title": "Perfil público de João Silva", "source": "linkedin"},
        {"profile": "Acme Corp", "source": "instagram"},
        {"value": "Acme Corp", "source": "dodf"},
    ]

    bridge = VectorGraphBridge()
    graph = bridge.ingest_items(sample_results)

    print("Graph model:")
    print(graph)

    print("Similar entities for 'João Silva':")
    for entity_id, score in bridge.query_similar("João Silva", top_k=3):
        print(f"  - {entity_id}: {score:.4f}")

    bridge.export_graph(graph)


if __name__ == "__main__":
    main()
