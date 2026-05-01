# Architecture Decision Record: Vector and Graph Database

## Status
**Accepted** - April 24, 2026

## Context
The Buscador OSINT project requires advanced data storage solutions for:
- Vector embeddings to support RAG (Retrieval-Augmented Generation) functionality
- Graph database for relationship inference in dossier generation

Group 11 was tasked with evaluating options and providing recommendations.

## Decision
We have implemented a **hybrid approach**:

### Vector Database: Custom In-Memory Store
- **Implementation**: Hash-based embeddings with cosine similarity
- **Location**: `vector_graph_database/vector_db.py`
- **Rationale**: Zero infrastructure overhead, deterministic results, sufficient for current scale
- **Future Path**: Migrate to Qdrant when scaling requires dedicated vector DB

### Graph Database: Neo4j Community
- **Implementation**: Neo4j with Cypher queries
- **Location**: Already integrated in main docker-compose.yml
- **Rationale**: Complex relationship traversals, built-in algorithms, team familiarity
- **Status**: Production-ready, already in use

## Alternatives Considered

### Vector Options Rejected:
- **pgvector**: Would require PostgreSQL setup complexity
- **Weaviate**: Overkill for current requirements, high memory footprint
- **Qdrant**: Excellent but unnecessary complexity at current scale

### Graph Options Rejected:
- **PostgreSQL CTEs**: Insufficient for complex multi-hop traversals
- **Apache AGE**: Limited community support, fewer features than Neo4j

## Consequences

### Positive
- **Zero infrastructure cost** for vector storage (in-memory)
- **Immediate functionality** without setup delays
- **Deterministic embeddings** using SHA-256 hashing
- **Neo4j integration** already proven in production
- **Team familiarity** with chosen technologies

### Negative
- **Vector scaling limitations** - will need migration path
- **Neo4j memory requirements** - requires 1GB+ heap
- **SSPL license concerns** for Neo4j commercial use
- **Single point of failure** for in-memory vector store

### Risks
- **Data loss** on restart for vector store (acceptable for embeddings)
- **Performance degradation** with large entity sets
- **License compliance** if project goes commercial

## Implementation Details

### Components Delivered
1. **VectorStore** - In-memory embedding storage
2. **Neo4jGraphStore** - Graph export with fallback
3. **VectorGraphBridge** - Integration layer
4. **Demo Application** - `run_demo.py`
5. **Web Crawlers Integration** - `tasks.py`

### Docker Integration
```yaml
# Neo4j service (already in main docker-compose.yml)
neo4j:
  image: neo4j:latest
  environment:
    - NEO4J_AUTH=neo4j/osint123
    - NEO4J_PLUGINS=["apoc"]
```

### Key Features
- **Entity extraction** from search results
- **Co-occurrence relationship detection**
- **Similar entity queries** with cosine similarity
- **Graph export** to Neo4j for complex analysis
- **Graceful fallback** when Neo4j unavailable

## Dependencies

### Group 17 (RAG) Coordination
- **Current**: Custom vector store compatible with RAG needs
- **Future**: Qdrant migration path aligns with Group 17's stack
- **Action Required**: Validate approach with Group 17

### Infrastructure Dependencies
- **Neo4j**: Already running in production
- **Python**: No additional dependencies required
- **Memory**: Minimal overhead for vector store

## Validation Required

- [ ] **Group 17 Review**: Confirm vector approach meets RAG requirements
- [ ] **Performance Testing**: Benchmark with realistic OSINT data
- [ ] **License Review**: Legal validation of Neo4j SSPL usage
- [ ] **Scale Testing**: Verify limits of in-memory approach

## Future Considerations

### Vector Database Evolution
1. **Phase 1**: Current in-memory implementation (✅ Complete)
2. **Phase 2**: Add persistence layer for embeddings
3. **Phase 3**: Migrate to Qdrant for production scaling
4. **Phase 4**: Advanced features (hybrid search, filtering)

### Graph Database Enhancements
1. **Phase 1**: Basic Neo4j integration (✅ Complete)
2. **Phase 2**: Add graph algorithms (centrality, community detection)
3. **Phase 3**: Real-time graph updates
4. **Phase 4**: Advanced visualization and analytics

## Communication Plan

### Internal Communication
- **Team Announcement**: Decision shared in project meeting
- **Documentation**: EVALUATION.md and DECISION_RECORD.md created
- **Code Comments**: Implementation documented in source code

### External Coordination
- **Group 17**: Schedule review meeting for vector alignment
- **Project Lead**: Present decision in next architecture review
- **Documentation**: Update main project README and architecture docs

## Success Metrics

### Technical Metrics
- **Query Performance**: <100ms for similarity searches
- **Memory Usage**: <500MB for vector store at current scale
- **Integration Success**: Zero breaking changes to existing code

### Business Metrics
- **Time to Value**: Immediate functionality without infrastructure setup
- **Development Velocity**: No learning curve for team
- **Operational Overhead**: Minimal additional monitoring required

---

**Decision Made By:** Group 11  
**Date:** April 24, 2026  
**Review Date:** June 30, 2026  
**Status:** Accepted - Implementation Complete
