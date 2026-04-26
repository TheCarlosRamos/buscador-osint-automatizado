import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from vector_graph_database.integration import VectorGraphBridge


def main() -> None:
    sample_results = [
        {"value": "João Silva", "source": "google"},
        {"title": "Perfil público de João Silva", "source": "linkedin"},
        {"profile": "Acme Corp", "source": "instagram"},
        {"value": "Acme Corp", "source": "dodf"},
    ]

    bridge = VectorGraphBridge()
    result = bridge.ingest_items(sample_results)

    print("Entity relationships (simplified approach):")
    print(result)

    print("\nSimilar entities for 'João Silva':")
    similar_docs = bridge.query_similar("João Silva", top_k=3)
    for entity_id, score in similar_docs:
        print(f"  - {entity_id}: {score:.4f}")

    print("\nRelationship analysis:")
    relationships = bridge.analyze_relationships(result["entities"], similar_docs)
    for entity, rel_data in relationships.items():
        print(f"  - {entity}: {rel_data}")

    print("\nEntity extraction demo:")
    sample_text = "João Silva trabalha na Acme Corp em Brasília"
    entities = bridge.extract_entities(sample_text)
    print(f"  Text: '{sample_text}'")
    print(f"  Extracted entities: {entities}")


if __name__ == "__main__":
    main()
