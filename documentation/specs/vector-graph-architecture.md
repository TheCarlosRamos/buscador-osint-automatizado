# Especificação Arquitetural: Vector & Graph Database

## Status
**Proposta Aprovada** - Grupo 11  
**Data:** 24 de Abril de 2026  
**Coordenação:** Grupo 17 (RAG), Grupo 26 (Crawlers)

## 1. Escolha da Tecnologia

### Vector Database: **Hybrid Approach**

**Fase 1 - Custom In-Memory Store:**
- **Tecnologia:** Hash-based embeddings SHA-256
- **Similaridade:** Cosseno
- **Justificativa:** Zero infraestrutura, resultados determinísticos, escala atual suficiente

**Fase 2 - Qdrant (Futuro):**
- **Tecnologia:** Qdrant vector database
- **Justificativa:** Performance superior, já usado pelo Grupo 17, path de migração claro

### Graph Database: **Neo4j Community**

- **Tecnologia:** Neo4j com Cypher queries
- **Justificativa:** 
  - Traversals complexos (3+ hops) para inferência OSINT
  - Algoritmos built-in (PageRank, community detection)
  - Visualização nativa (Neo4j Browser)
  - Já em produção no projeto

## 2. Modelo de Dados

### Schema Vector Store

```python
# Entity: Entidade OSINT
{
  "entity_id": "string",           # Ex: "João Silva"
  "embedding": [float32, 32],      # Hash SHA-256 normalizado
  "sources": ["string"],           # Fontes: ["google", "linkedin", ...]
  "metadata": {
    "first_seen": "timestamp",
    "last_updated": "timestamp",
    "confidence": "float"
  }
}
```

### Schema Graph Database

```cypher
// Nós
(:Entidade {id: string, type: string, sources: [string]})
(:Pessoa {id: string, name: string})
(:Organizacao {id: string, name: string})
(:Local {id: string, name: string})

// Arestas
(:Entidade)-[:RELACIONADO {type: string, strength: float}]->(:Entidade)
(:Pessoa)-[:TRABALHA_EM]->(:Organizacao)
(:Pessoa)-[:LOCALIZADO_EM]->(:Local)
```

### Separação com PostgreSQL

| Componente | PostgreSQL | Vector Store | Graph DB |
|------------|------------|---------------|-----------|
| Metadados de busca | ✅ | ❌ | ❌ |
| Audit logs | ✅ | ❌ | ❌ |
| Embeddings | ❌ | ✅ | ❌ |
| Relacionamentos | ❌ | ❌ | ✅ |
| Evidências (screenshots) | ✅ (MinIO refs) | ❌ | ❌ |

## 3. Fluxo de Ingestão

### Pipeline ETL

```mermaid
graph TD
    A[Crawlers Grupo 26] --> B[Aggregation Service]
    B --> C[Entity Extraction]
    C --> D[Embedding Generation]
    D --> E[Vector Store]
    C --> F[Relationship Detection]
    F --> G[Graph Database]
    
    E --> H[RAG Module Grupo 17]
    G --> I[Dossier Generation]
    
    J[PostgreSQL Grupo 11] --> K[Metadata & Audit]
    A --> K
```

### Detalhamento do Fluxo

**1. Geração de Embeddings:**
- **Quem:** `VectorGraphBridge.ingest_items()` no backend worker
- **Quando:** Após cada busca completar (real-time)
- **Como:** SHA-256 hash → normalização → vetor 32D

**2. Fonte de Dados:**
- **Entrada:** JSON agregado dos crawlers
- **Formato:** `{"value": "...", "title": "...", "source": "..."}`
- **Extração:** `_extract_entity_text()` prioriza value > title > profile

**3. Frequência de Atualização:**
- **Padrão:** Por busca (event-driven)
- **Batch:** Opção para reprocessamento via CLI
- **Cache:** In-memory com persistência opcional

## 4. Integração com Outros Componentes

### Backend API (Grupo 15/16)

```python
# Endpoint para busca semântica
GET /api/v1/search/semantic?query={text}&limit={int}

# Endpoint para análise de relacionamentos  
GET /api/v1/graph/relationships?entity={id}&depth={int}

# Endpoint para similaridade de entidades
GET /api/v1/entities/similar/{id}
```

### Crawlers (Grupo 26)

**Formato de Saída Requerido:**
```json
{
  "results": [
    {
      "value": "João Silva",
      "source": "google",
      "url": "https://...",
      "timestamp": "2026-04-24T10:00:00Z",
      "metadata": {...}
    }
  ]
}
```

### RAG Module (Grupo 17)

**Consumo de Embeddings:**
```python
from vector_graph_database.integration import VectorGraphBridge

bridge = VectorGraphBridge()
similar_docs = bridge.query_similar(user_query, top_k=5)
# Retorna documentos relevantes para LLM context
```

### PostgreSQL (Grupo 11)

**Separação de Responsabilidades:**
- **PostgreSQL:** Metadados, audit, configurações, evidências
- **Vector Store:** Apenas embeddings e similaridade
- **Graph DB:** Apenas relacionamentos e traversals

## 5. Infraestrutura

### Docker Compose

```yaml
services:
  # Vector Store (Fase 2)
  qdrant:
    image: qdrant/qdrant:latest
    ports:
      - "6333:6333"
    volumes:
      - qdrant_data:/qdrant/storage
    environment:
      - QDRANT__SERVICE__HTTP_PORT=6333
    profiles:
      - production  # Apenas quando necessário
  
  # Graph Database
  neo4j:
    image: neo4j:latest
    ports:
      - "7474:7474"  # Browser
      - "7687:7687"  # Bolt
    environment:
      - NEO4J_AUTH=neo4j/osint123
      - NEO4J_PLUGINS=["apoc"]
      - NEO4J_dbms_memory_heap_initial__size=1G
      - NEO4J_dbms_memory_heap_max__size=2G
    volumes:
      - neo4j_data:/data
      - neo4j_logs:/logs
    healthcheck:
      test: ["CMD", "cypher-shell", "-u", "neo4j", "-p", "osint123", "RETURN 1"]
      interval: 30s
      timeout: 10s
      retries: 3

volumes:
  qdrant_data:
  neo4j_data:
  neo4j_logs:
```

### Estimativa de Recursos

| Serviço | Memória | CPU | Disco | Observações |
|---------|---------|-----|-------|-------------|
| Neo4j | 2GB heap + 1GB system | 2 vCPU | 10GB+ | Cresce com dados |
| Qdrant | 512MB - 2GB | 1 vCPU | 5GB+ | Opcional, Fase 2 |
| Vector Store (memória) | <100MB | <1 vCPU | 0 | Current implementation |

### Health Checks

```bash
# Neo4j
curl http://localhost:7474/db/system/

# Qdrant (quando implementado)
curl http://localhost:6333/health

# Vector Store (Python)
python -c "from vector_graph_database import VectorStore; print('OK')"
```

## 6. Formato da Entrega

### Artefatos Criados

1. **`documentation/specs/vector-graph-architecture.md`** - Esta especificação
2. **`vector-graph-database/`** - Implementação completa
3. **`vector-graph-database/EVALUATION.md`** - Análise comparativa técnica
4. **`vector-graph-database/DECISION_RECORD.md`** - Registro arquitetônico
5. **Diagramas** - Mermaid integrados nesta especificação

### Validação Requerida

- [ ] **Grupo 17 (RAG):** Validar abordagem vetorial
- [ ] **Grupo 26 (Crawlers):** Confirmar formato de saída
- [ ] **Grupo 15/16 (Backend):** Revisar endpoints propostos
- [ ] **Infraestrutura:** Aprovar provisionamento Docker

### Próximos Passos

1. **Validação:** Presentar especificação aos grupos dependentes
2. **Implementação:** Já concluída (branch `vector-database-graph`)
3. **Testes:** Performance com dados OSINT realísticos
4. **Produção:** Merge após validação de todos os grupos

---

**Document Version:** 1.0  
**Last Updated:** 2026-04-24  
**Review Date:** 2026-06-30
