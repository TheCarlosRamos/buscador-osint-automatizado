# Vector Graph Database Integration

This folder contains a lightweight integration layer for a vector store and a graph store, designed to connect with the existing `web_crawlers_` backend.

## What it provides

- `VectorStore` — in-memory text embeddings with cosine similarity.
- `Neo4jGraphStore` — optional export to Neo4j if the `neo4j` driver is installed.
- `VectorGraphBridge` — bridges search results to both vector storage and graph export.
- `run_demo.py` — a runnable sample that executes ingest and similarity queries.

## Integration with `web_crawlers_`

The `web_crawlers_/backend/workers/tasks.py` file is updated to load this package when available and to export inferred graphs after search execution.

## Execution

Run the demo locally:

```bash
python vector-graph-database/run_demo.py
```

If Neo4j is available and the driver is installed, the graph export will also run. Otherwise, graph export will be skipped gracefully.
