# RAG System Architecture — Vector + Inference + LLM

Reference: [Issue #11 — RAG Module](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/11)

---

## Overview

The RAG (Retrieval-Augmented Generation) module is responsible for correlating entities, inferring links from vectorized evidence, and providing natural language explanations for links discovered during OSINT investigations. It prioritizes **data sovereignty** by using 100% locally-hosted AI models and infrastructure.

```
┌─────────────┐      ┌─────────────┐      ┌───────────────┐
│  Data       │─────>│  Ingestion  │─────>│  Qdrant       │
│  Storage    │      │  Service    │      │  (Vector DB)  │
│  (JSON)     │      │             │      │               │
└─────────────┘      └──────┬──────┘      └───────┬───────┘
                            │                     │
                   ┌────────▼────────┐            │
                   │  spaCy NER      │            │
                   │  (Extraction)   │            │
                   └────────┬────────┘            │
                            └──────────┬──────────┘
                            │
      ┌─────────────────────▼─────────────────────┐
      │  Inference Engine (Rules + Vectors)       │
      └─────────────────────┬─────────────────────┘
                            │
      ┌─────────────────────▼─────────────────────┐
      │  OpenRouter (LLM Explainer API)           │
      └─────────────────────┬─────────────────────┘
                            │
                     ┌──────▼──────┐
                     │  FastAPI    │
                     │  (Dossier)  │
                     └─────────────┘
```

---

## Module Structure

The RAG module now lives as a domain inside the unified backend API:

```
backend/
├── src/
│   ├── main.py              # Unified FastAPI application
│   └── rag/
│       ├── router.py        # Mounts RAG endpoints under /api/v1
│       ├── config.py        # Pydantic Settings (Qdrant, Redis, SeaweedFS, OpenRouter)
│       ├── api/v1/          # Versioned API endpoints (ingestion, vinculos, health)
│       ├── db/              # Qdrant client initialization
│       ├── services/        # Ingestion, extraction, retrieval, inference
│       └── workers/         # Celery tasks registered in the backend app
├── tests/rag/               # RAG test suite
└── rag_services/            # Local support services for RAG
```

---

## Components

### Configuration (`backend/src/rag/config.py`)

Uses `Pydantic Settings` to load environment variables. Key sections include:

| Category | Variables | Description |
|---|---|---|
| **Qdrant** | `QDRANT_HOST`, `QDRANT_PORT` | Connection to the Vector database |
| **SeaweedFS** | `SEAWEEDFS_ENDPOINT_URL`, `SEAWEEDFS_BUCKET_NAME` | S3-compatible scrap storage |
| **OpenRouter** | `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `OPENROUTER_BASE_URL`, `LLM_TIMEOUT_SECONDS`, `LLM_NUM_PREDICT`, `LLM_POST_EXPLANATION_LIMIT` | Connection to the Chat Completions compatible LLM API |
| **Models** | `EMBEDDING_MODEL_NAME` | MiniLM model for semantic search |

### Ingestion & Extraction (`services/ingestion/`, `services/extraction/`)

- **Chunking:** Semantic splitting of text data for vector storage.
- **NER (spaCy):** Extracts entities (People, Orgs, Locations) using `pt_core_news_lg` and custom rules for police-specific terminology (vulgos, factions).

### Relationship Inference (`services/inference/`)

- **Inference Engine:** Implements RF06 (Link Inference) using deterministic rules:
  - **Co-occurrence:** Entities appearing in the same documents.
  - **Common Context:** Same organizations or locations.
- **Scoring:** Aggregates rule hits into a 0.0-1.0 confidence score.

### LLM Explainer (`services/llm/`)

- **OpenRouter:** Wraps the `mistralai/mistral-small-2603` model through the OpenAI-compatible Chat Completions endpoint.
- **Responsibility:** **Only** generates natural language explanations for discovered links. It does NOT decide on the existence of the link.
- **Data Safety:** Context is limited to the top-K relevant chunks from Qdrant.

### API & Dossier (`api/v1/`, `services/dossie/`)

- **`/dossie/{alvo_id}`:** Compiles all findings into a structured Pydantic object containing the target info, related entities, timeline, link explanations, and LLM explanations for scraped post contents.
- **`/health`:** Active probe of dependent services (SeaweedFS, Qdrant, Redis) and OpenRouter configuration.

---

## Setup

### Prerequisites

- Python 3.12+
- Poetry
- Docker and Docker Compose

### 1. Start Support Services

```bash
cd backend
docker compose -f rag_services/docker-compose.yml up -d
```

Starts Qdrant (6333), Redis, and SeaweedFS. LLM generation uses OpenRouter via `OPENROUTER_API_KEY`.

### 2. Install Dependencies

```bash
cd backend
poetry install
```

### 3. Start API

```bash
poetry run uvicorn src.main:app --reload
```

---

## Testing

### Structure

```
backend/tests/rag/
├── services/       # Logic testing with mocks
├── workers/        # Celery task tests
└── integration/    # Testing against real Qdrant/SeaweedFS containers
```

### Running Tests

```bash
cd backend
poetry run pytest tests/rag
```

---

## Security & Privacy (LGPD)

- **Soberana Total:** No data leaves the local infrastructure. No external API calls to OpenAI/Anthropic.
- **Data Minimization:** PII masking (e.g., CPF) before graph visualization where applicable.
- **Chain of Custody:** Metadata in Qdrant payloads includes the source document SHA-256 for evidence integrity.
- **Traceability:** LLM explanations are clearly marked as AI-generated and include the source chunks used as evidence.
