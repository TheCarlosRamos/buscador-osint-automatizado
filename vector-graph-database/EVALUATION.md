# Vector and Graph Database Evaluation

## Executive Summary

This document evaluates technology options for the Buscador OSINT project's advanced data storage needs: vector database for RAG embeddings and graph database for relationship inference.

**Group:** 11  
**Date:** April 2026  
**Coordination:** Vector DB choice impacts Group 17 (RAG). Graph DB impacts dossier generation.

## Evaluation Criteria

1. **Infrastructure Complexity** - Setup and maintenance overhead
2. **Performance** - Query speed and scalability  
3. **Integration Effort** - Compatibility with existing stack
4. **Resource Requirements** - Memory, CPU, storage needs
5. **Community Support** - Documentation and troubleshooting resources
6. **License Compliance** - Open source compatibility
7. **Feature Completeness** - Required capabilities out-of-box

## Vector Database Options

### pgvector (PostgreSQL Extension)

| Criteria | Score | Justification |
|----------|-------|---------------|
| Infrastructure Complexity | 9/10 | Leverages existing PostgreSQL, zero new services |
| Performance | 7/10 | Good for <1M vectors, degrades on larger sets |
| Integration Effort | 9/10 | Native SQL, familiar to team |
| Resource Requirements | 8/10 | Moderate overhead, shares PostgreSQL resources |
| Community Support | 8/10 | Growing PostgreSQL extension ecosystem |
| License Compliance | 10/10 | PostgreSQL license (permissive) |
| Feature Completeness | 6/10 | Basic vector ops, no advanced features |
| **Overall** | **8.1/10** | **Best for simplicity** |

### Weaviate (Dedicated Vector DB)

| Criteria | Score | Justification |
|----------|-------|---------------|
| Infrastructure Complexity | 5/10 | New service, additional monitoring required |
| Performance | 9/10 | Purpose-built, excellent hybrid search |
| Integration Effort | 6/10 | GraphQL API, learning curve for team |
| Resource Requirements | 5/10 | High memory footprint, separate service |
| Community Support | 7/10 | Good docs, smaller than PostgreSQL |
| License Compliance | 8/10 | BSD-3 license |
| Feature Completeness | 10/10 | Auto-vectorization, hybrid search, filtering |
| **Overall** | **7.1/10** | **Best for features** |

### Qdrant (Dedicated Vector DB)

| Criteria | Score | Justification |
|----------|-------|---------------|
| Infrastructure Complexity | 6/10 | New service but Docker-native |
| Performance | 10/10 | Rust-based, highest performance |
| Integration Effort | 7/10 | gRPC API, good Python client |
| Resource Requirements | 7/10 | Efficient, but still separate service |
| Community Support | 6/10 | Newer, smaller community |
| License Compliance | 10/10 | Apache 2.0 license |
| Feature Completeness | 8/10 | Excellent filtering, no auto-vectorization |
| **Overall** | **7.7/10** | **Best for performance** |

## Graph Database Options

### Neo4j Community

| Criteria | Score | Justification |
|----------|-------|---------------|
| Infrastructure Complexity | 6/10 | New service, but well-documented |
| Performance | 9/10 | Excellent for complex traversals |
| Integration Effort | 8/10 | Cypher language, good Python driver |
| Resource Requirements | 5/10 | Memory intensive (min 1GB heap) |
| Community Support | 10/10 | Largest graph DB community |
| License Compliance | 6/10 | SSPL license concerns for commercial use |
| Feature Completeness | 10/10 | Graph algorithms, visualization, GDS |
| **Overall** | **7.7/10** | **Best for features** |

### PostgreSQL Recursive CTEs

| Criteria | Score | Justification |
|----------|-------|---------------|
| Infrastructure Complexity | 10/10 | No new infrastructure |
| Performance | 4/10 | Poor for 3+ hop traversals |
| Integration Effort | 10/10 | Pure SQL, familiar to team |
| Resource Requirements | 9/10 | Leverages existing PostgreSQL |
| Community Support | 10/10 | PostgreSQL community |
| License Compliance | 10/10 | PostgreSQL license |
| Feature Completeness | 3/10 | No graph algorithms, complex queries |
| **Overall** | **6.6/10** | **Best for simplicity** |

### Apache AGE (PostgreSQL Extension)

| Criteria | Score | Justification |
|----------|-------|---------------|
| Infrastructure Complexity | 9/10 | Extension, no new service |
| Performance | 7/10 | Better than CTEs, worse than Neo4j |
| Integration Effort | 8/10 | Cypher-like syntax in PostgreSQL |
| Resource Requirements | 8/10 | Shares PostgreSQL resources |
| Community Support | 5/10 | Smaller community, newer project |
| License Compliance | 10/10 | Apache 2.0 license |
| Feature Completeness | 6/10 | Basic graph ops, limited algorithms |
| **Overall** | **7.6/10** | **Best middle ground** |

## Recommendations

### Vector Database: **Hybrid Approach**

**Primary:** Custom in-memory vector store (current implementation)  
**Secondary:** Qdrant for production scaling

**Justification:**
- Current implementation meets immediate needs with zero infrastructure
- Hash-based embeddings provide deterministic results
- Cosine similarity sufficient for OSINT entity matching
- Qdrant ready for production when scale requires it
- Aligns with Group 17's existing Qdrant usage

### Graph Database: **Neo4j Community**

**Justification:**
- Already integrated in main stack (docker-compose.yml)
- Complex relationship inference requires 3+ hop traversals
- Built-in visualization valuable for dossier generation
- Graph algorithms (PageRank, community detection) useful for OSINT
- Team familiarity with Cypher queries
- License acceptable for academic/research use

## Docker Compose Configuration

```yaml
services:
  # Vector Database (Qdrant) - for production scaling
  qdrant:
    image: qdrant/qdrant:latest
    ports:
      - "6333:6333"
    volumes:
      - qdrant_data:/qdrant/storage
    environment:
      - QDRANT__SERVICE__HTTP_PORT=6333
      - QDRANT__SERVICE__GRPC_PORT=6334
  
  # Graph Database (Neo4j) - already in main stack
  neo4j:
    image: neo4j:latest
    ports:
      - "7474:7474"
      - "7687:7687"
    environment:
      - NEO4J_AUTH=neo4j/osint123
      - NEO4J_PLUGINS=["apoc"]
    volumes:
      - neo4j_data:/data

volumes:
  qdrant_data:
  neo4j_data:
```

## Example Queries

### Vector Similarity Search

```python
from vector_graph_database.integration import VectorGraphBridge

bridge = VectorGraphBridge()

# Find similar entities
similar_entities = bridge.query_similar("João Silva", top_k=5)
for entity_id, score in similar_entities:
    print(f"Entity: {entity_id}, Similarity: {score:.4f}")
```

### Graph Traversal

```cypher
// Find 2-hop connections
MATCH (e1:Entidade {id: "João Silva"})-[:RELACIONADO]->(e2:Entidade)-[:RELACIONADO]->(e3:Entidade)
RETURN e1.id as source, e2.id as intermediate, e3.id as target

// Find entities with most connections
MATCH (e:Entidade)-[:RELACIONADO]->(connected)
WITH e, count(connected) as connection_count
RETURN e.id, connection_count
ORDER BY connection_count DESC
LIMIT 10

// Find shortest path between entities
MATCH (start:Entidade {id: "João Silva"}), (end:Entidade {id: "Acme Corp"})
MATCH path = shortestPath((start)-[:RELACIONADO*]-(end))
RETURN path
```

## Integration Status

- ✅ **Vector Store**: Implemented in `vector_db.py`
- ✅ **Graph Store**: Implemented in `graph_db.py` 
- ✅ **Bridge Integration**: Implemented in `integration.py`
- ✅ **Web Crawlers**: Integrated in `web_crawlers_/backend/workers/tasks.py`
- ✅ **Demo**: Available in `run_demo.py`
- ✅ **Docker**: Neo4j in main docker-compose.yml

## Next Steps

1. **Validate with Group 17**: Confirm vector approach aligns with RAG requirements
2. **Performance Testing**: Benchmark current implementation vs. Qdrant
3. **License Review**: Confirm Neo4j SSPL compatibility
4. **Documentation**: Update project architecture diagrams
5. **Monitoring**: Set up health checks for Neo4j service

## Decision Record

**Date:** April 24, 2026  
**Decision:** Adopt hybrid vector approach + Neo4j for graph  
**Rationale:** Balances immediate functionality with future scalability  
**Dependencies:** Group 17 validation for vector component
