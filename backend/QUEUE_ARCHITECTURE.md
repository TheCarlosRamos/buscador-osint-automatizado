# Queue System Architecture — Celery, Redis + Kafka

Reference: [Issue #25 — Queue System](https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/25)

---

## Overview

The queue system is a decoupled module that powers asynchronous operations in the Buscador OSINT backend: scraper task dispatch, result collection, retry logic, dead letter queue management, monitoring, and event notification. Task execution is built on **Celery 5.4+** with **Redis 7** as both broker and result backend. Domain notifications are published through **Kafka 3.8 in KRaft mode** so the dossier/search lifecycle can be consumed by real-time clients such as SSE/WebSocket endpoints.

```
┌─────────────┐     ┌───────────┐     ┌──────────────────┐
│  FastAPI    │────>│  Celery   │────>│  Redis 7         │
│  (dispatch) │     │  Worker   │     │  (broker +       │
│             │     │           │     │   result backend)│
└──────┬──────┘     └─────┬─────┘     └──────────────────┘
       │                  │
       │                  ├── scrapers / evidence / default queues
       │                  └── Redis dead_letter queue
       │
       ▼
┌─────────────┐
│ Kafka 3.8   │── dossier.events / search.events / system.alerts
│ KRaft       │── events.dead-letter
└─────────────┘
```

## Module Structure

```
backend/src/
├── core/
│   ├── config.py          # Pydantic Settings (RedisSettings, CelerySettings, KafkaSettings)
│   └── celery_app.py      # Celery instance, broker config, task routes
├── events/
│   ├── schemas.py         # Kafka event schema + supported event types
│   └── kafka.py           # Kafka publisher + dead-letter publishing
└── queue/
    ├── retry.py           # Exponential backoff policy
    ├── base_task.py       # BaseScraperTask with retry, audit logging, DLQ hooks
    ├── dlq.py             # DLQManager — send, list, replay, purge
    ├── router.py          # FastAPI admin endpoints for DLQ
    ├── health.py          # Redis health check + queue depth probes
    ├── monitoring.py      # Prometheus metrics (queue depth, throughput, failures)
    └── beat_schedules.py  # Periodic tasks (health check, data retention purge)
```

The `queue/` package is intentionally self-contained for Celery/Redis task execution. The `events/` package is the Kafka-facing notification layer and keeps event schemas, producer concerns, and dead-letter publishing separate from task execution internals.

---

## Components

### Configuration (`core/config.py`)

Pydantic Settings classes load all configuration from environment variables:

| Class | Env prefix | Key fields |
|---|---|---|
| `PostgresSettings` | `POSTGRES_` | `user`, `password`, `host`, `port`, `db` |
| `RedisSettings` | `REDIS_` | `host`, `port`, `db`, `password`, `max_memory` |
| `CelerySettings` | `CELERY_` | `broker_url`, `result_backend`, `task_serializer`, `accept_content`, `beat_dburi`, `beat_schema` |
| `KafkaSettings` | `KAFKA_` | `bootstrap_servers`, `client_id`, topic names, partition counts, retention, dead-letter topic |

No secrets are hardcoded. The `RedisSettings.url` property builds the connection string dynamically.

### Celery Application (`core/celery_app.py`)

- App name: `buscador_osint`
- Serialization: **JSON only** (`task_serializer`, `result_serializer`, `accept_content` are all `json`). Pickle is explicitly excluded for security (Bandit B301).
- Task routing:
  - `src.queue.*scraper*` -> `scrapers` queue
  - `src.queue.*evidence*` -> `evidence` queue
  - Everything else -> `default` queue
- Auto-discovers tasks in `src.queue`

### Kafka Event Publishing (`events/`)

Kafka is used for asynchronous domain notifications consumed by real-time clients. It does not replace Celery/Redis task execution; it publishes lifecycle events that describe search and dossier progress.

The canonical event schema is:

```json
{
  "event_type": "DOSSIER_GENERATION_COMPLETED",
  "search_id": "search-123",
  "dossier_id": "dossier-456",
  "timestamp": "2026-04-22T18:01:29Z",
  "user_id": "user-789",
  "details": {}
}
```

Supported event types are defined in `EventType`:

| Lifecycle | Event types |
|---|---|
| Dossier generation | `DOSSIER_GENERATION_STARTED`, `DOSSIER_GENERATION_PROGRESS`, `DOSSIER_GENERATION_COMPLETED`, `DOSSIER_GENERATION_FAILED` |
| Search | `SEARCH_STARTED`, `SEARCH_COMPLETED`, `SEARCH_FAILED` |
| Scraper | `SCRAPER_STARTED`, `SCRAPER_COMPLETED`, `SCRAPER_FAILED` |
| ETL | `ETL_STARTED`, `ETL_COMPLETED`, `ETL_FAILED` |

`KafkaEventPublisher` publishes JSON messages through `confluent-kafka`. It is producer-injectable so unit tests can validate behavior without a live Kafka broker.

### Kafka Topics

Kafka topics are provisioned by the `kafka-init` service in `docker-compose.yml` using `--if-not-exists`, so startup is idempotent.

| Topic | Partitions | Retention | Purpose |
|---|---:|---:|---|
| `dossier.events` | 3 | 7 days | Dossier generation lifecycle notifications |
| `search.events` | 6 | 3 days | Search and scraper lifecycle notifications |
| `system.alerts` | 1 | 30 days | Ordered operational/system alerts |
| `events.dead-letter` | 3 | 30 days | Unprocessable Kafka event envelopes |

The default host bootstrap server is `localhost:9092`. Containers use the internal listener `kafka:29092`.

### Kafka Dead Letter Topic

Kafka event dead letters are separate from the Redis/Celery task DLQ. `events.dead-letter` captures event payloads that cannot be processed by an event consumer or publisher pipeline.

Dead-letter envelope:

```json
{
  "id": "uuid",
  "source_topic": "dossier.events",
  "error": "consumer validation failed",
  "raw_event": {},
  "timestamp": "2026-04-22T18:01:29Z"
}
```

`KafkaEventPublisher.capture_unprocessable_event(...)` publishes this envelope to the configured dead-letter topic.

### Retry Policy (`queue/retry.py`)

Exponential backoff as specified in Issue #25:

| Retry # | Delay |
|---|---|
| 1st | 60 seconds |
| 2nd | 300 seconds (5 min) |
| 3rd | 900 seconds (15 min) |

After 3 retries the task is marked as failed and sent to the dead letter queue. The `get_retry_delay(retries)` function clamps to the last value for any retry beyond the list length.

### Base Scraper Task (`queue/base_task.py`)

`BaseScraperTask` extends `celery.Task` and provides:

- **`max_retries = 3`** with `acks_late = True` for at-least-once delivery
- **`before_start`** — structured log with task name, ID, args, and timestamp (audit trail)
- **`after_return`** — structured log with status and elapsed time
- **`on_retry`** — warning log with retry count and exception
- **`on_failure`** — error log; flags when retries are exhausted
- **`retry_with_backoff(exc)`** — convenience method that applies the exponential backoff delay

All scraper tasks should inherit from `BaseScraperTask`:

```python
@app.task(base=BaseScraperTask, bind=True, name="src.queue.portal_scraper")
def portal_scraper(self, query: str):
    try:
        return scrape_portal(query)
    except TransientError as exc:
        self.retry_with_backoff(exc=exc)
```

### Dead Letter Queue (`queue/dlq.py`)

`DLQManager` stores failed tasks in a Redis list (`dead_letter` key):

| Method | Description |
|---|---|
| `send_to_dlq(task_name, task_id, args, kwargs, exception)` | Write a failed task entry; returns the DLQ entry ID |
| `list_dlq(limit, offset)` | Paginated retrieval of DLQ entries |
| `get_entry(entry_id)` | Lookup a specific entry by ID |
| `replay_task(entry_id, celery_app)` | Re-dispatch the task and remove from DLQ |
| `purge()` | Delete all DLQ entries |
| `count()` | Number of entries in the DLQ |

Each DLQ entry stores: `id`, `task_name`, `task_id`, `args`, `kwargs`, `exception` (message only, no tracebacks — LGPD consideration), and `timestamp`.

### DLQ Admin Endpoints (`queue/router.py`)

FastAPI router mounted at `/api/admin/dlq`:

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/admin/dlq` | List entries (paginated: `?limit=100&offset=0`) |
| `POST` | `/api/admin/dlq/{entry_id}/replay` | Replay a specific failed task |
| `DELETE` | `/api/admin/dlq` | Purge all entries |

### Health Checks (`queue/health.py`)

- **`check_redis_health(client)`** — Runs `PING`, queries `INFO memory` and `INFO server`. Returns `{"status": "healthy/unhealthy", "memory_used", "memory_peak", "uptime_seconds"}`.
- **`check_queue_depths(client)`** — Returns `LLEN` for each queue: `default`, `scrapers`, `evidence`, `dead_letter`. Returns `-1` on error.

Kafka currently has a Docker Compose health check that lists topics through the broker. A FastAPI Kafka connectivity health endpoint is still a planned integration point.

### Monitoring (`queue/monitoring.py`)

Prometheus-compatible metrics:

| Metric | Type | Labels | Description |
|---|---|---|---|
| `celery_queue_depth` | Gauge | `queue_name` | Current tasks in queue |
| `celery_task_total` | Counter | `task_name`, `status` | Total tasks processed |
| `celery_task_failures_total` | Counter | `task_name` | Total task failures |
| `celery_task_duration_seconds` | Histogram | `task_name` | Execution time (buckets: 0.1s–300s) |

`update_queue_depths(redis_client)` refreshes all queue depth gauges from Redis.

### Beat Schedules (`queue/beat_schedules.py`)

| Schedule | Task | Interval |
|---|---|---|
| `health-check-scrapers` | `src.queue.tasks.health_check_scrapers` | Every 5 minutes |
| `data-retention-purge` | `src.queue.tasks.data_retention_purge` | Daily at 02:00 |

---

## Setup

### Prerequisites

- Python 3.12+
- Docker and Docker Compose (for Redis and Kafka)

### 1. Start Infrastructure

```bash
# From the repository root
docker compose up redis kafka kafka-init -d
```

This starts Redis 7 Alpine with:
- AOF persistence enabled
- `maxmemory 512mb` / `allkeys-lru` eviction
- Health check via `redis-cli ping`

It also starts Kafka 3.8 in KRaft mode and runs `kafka-init` to create all event topics.

### 2. Install Dependencies

```bash
cd backend
uv pip install --system -e ".[dev]"
```

### 3. Configure Environment

Copy the template and adjust as needed:

```bash
cp .env.example .env
```

Key variables:

| Variable | Default | Description |
|---|---|---|
| `REDIS_HOST` | `localhost` | Redis host |
| `REDIS_PORT` | `6379` | Redis port |
| `REDIS_PASSWORD` | (empty) | Redis password |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Celery broker |
| `CELERY_RESULT_BACKEND` | `redis://localhost:6379/0` | Celery result store |
| `KAFKA_BOOTSTRAP_SERVERS` | `localhost:9092` | Kafka bootstrap for host processes |
| `KAFKA_INTERNAL_BOOTSTRAP_SERVERS` | `kafka:29092` | Kafka bootstrap for Compose services |
| `KAFKA_DOSSIER_EVENTS_TOPIC` | `dossier.events` | Dossier lifecycle topic |
| `KAFKA_SEARCH_EVENTS_TOPIC` | `search.events` | Search lifecycle topic |
| `KAFKA_SYSTEM_ALERTS_TOPIC` | `system.alerts` | System alert topic |
| `KAFKA_DEAD_LETTER_TOPIC` | `events.dead-letter` | Kafka dead-letter topic |

### 4. Start a Celery Worker

```bash
celery -A backend.src.core.celery_app worker --loglevel=info
```

### 5. Start Celery Beat (scheduler)

```bash
celery -A backend.src.core.celery_app beat --loglevel=info
```

---

## Testing

### Test Structure

```
backend/tests/
├── conftest.py              # Shared fixtures, marker registration
├── unit/                    # Fast, no external services
│   ├── conftest.py          # Eager Celery app, fakeredis fixtures
│   ├── test_config.py       # RedisSettings, CelerySettings
│   ├── test_retry.py        # Exponential backoff logic
│   ├── test_base_task.py    # BaseScraperTask lifecycle hooks
│   ├── test_dlq.py          # DLQManager with fakeredis
│   ├── test_health.py       # Health checks with mocks
│   ├── test_kafka_events.py # Kafka event schema + publisher behavior
│   └── test_monitoring.py   # Prometheus metrics
└── integration/             # Requires running Redis
    ├── conftest.py          # Real Redis connection, auto-skip if unavailable
    ├── test_celery_worker.py
    ├── test_retry_real.py
    ├── test_dlq_real.py
    ├── test_health_redis.py
    └── test_beat_schedule.py
```

### Running Tests

```bash
cd backend

# Unit tests only (no Docker required)
python -m pytest tests/unit/ -m unit -v

# Integration tests (requires Redis)
docker compose up redis -d
python -m pytest tests/integration/ -m integration -v

# Full suite with coverage report
python -m pytest --cov=src --cov-report=html --cov-report=xml --cov-report=term-missing -v
```

Integration tests **skip gracefully** if Redis is not available — they won't fail your local run.

### Coverage

- **Current coverage:** 77% (exceeds the 60% threshold)
- HTML report: `backend/htmlcov/index.html`
- XML report: `backend/coverage.xml` (consumed by SonarCloud)
- Threshold enforced in CI and in `pyproject.toml` (`fail_under = 60`)

### What Is Tested

| Module | Unit Tests | Integration Tests | Coverage |
|---|---|---|---|
| `config.py` | Defaults, env loading, URL construction, json-only enforcement | — | 100% |
| `events/schemas.py` | Event contract, event type validation, dead-letter envelope | — | Covered via `test_kafka_events.py` |
| `events/kafka.py` | JSON publishing, delivery errors, unprocessable-event dead letters | — | Covered via `test_kafka_events.py` |
| `retry.py` | All delay values, clamping, spec compliance | — | 100% |
| `base_task.py` | Execution, max_retries, acks_late, retry_with_backoff, hooks | Worker execution, retry against Redis | 92% |
| `dlq.py` | send, list, get, paginate, purge, replay, count | send/retrieve, purge, ordering against Redis | 95% |
| `health.py` | Healthy/unhealthy mocks, queue depths | Live Redis health check, queue depths | 83% |
| `monitoring.py` | Metric existence, increment, observe, update_queue_depths | — | 100% |
| `beat_schedules.py` | — | Schedule existence, intervals, crontab type, queue options | 100% |

### Test Fixtures

- **`fake_redis`** (unit) — In-memory Redis mock via `fakeredis`. No network, no Docker.
- **`celery_app`** (unit) — Celery in `task_always_eager` mode. Tasks execute synchronously.
- **`redis_client`** (integration) — Real Redis connection. Auto-skips if Redis is down. Flushes DB on teardown.

---

## CI Pipeline

The `test-coverage` job in `.github/workflows/ci-quality.yml`:

1. Spins up a Redis 7 service container with health check
2. Installs backend dependencies with `uv`
3. Runs the full test suite with coverage
4. Uploads `coverage.xml` and `htmlcov/` as artifacts (30-day retention)

This runs in parallel with the existing Ruff, Bandit, and Safety jobs.

---

## Persistence Guarantees

Redis is configured with both AOF (Append-Only File) and RDB snapshots for production-grade task persistence. This ensures Celery tasks in the queue survive Redis process restarts and container restarts.

### Configuration (`infra/redis/redis.conf`)

| Setting | Value | Rationale |
|---|---|---|
| `appendonly` | `yes` | Every write is logged to the AOF file |
| `appendfsync` | `everysec` | Fsync once per second — at most 1s of data loss on crash |
| `aof-use-rdb-preamble` | `yes` | Faster AOF loads using RDB format for historical data |
| `save` | `60 1000` | RDB snapshot every 60s if 1000+ writes occurred |
| `maxmemory-policy` | `allkeys-lru` | Evicts least-recently-used keys under memory pressure |

### Durability Model

- **Normal shutdown / restart:** Zero data loss. AOF is flushed before shutdown.
- **Unexpected crash:** At most 1 second of data loss (`appendfsync everysec`).
- **Task redelivery:** `BaseScraperTask` uses `acks_late=True`, so tasks are redelivered by Celery if the worker crashes before acknowledging completion. Combined with AOF, this provides at-least-once delivery semantics.

### Verification

- **CI:** Integration tests verify AOF is enabled, appendfsync policy is correct, and data survives AOF rewrite (`tests/integration/test_redis_persistence.py`).
- **Manual:** `bash infra/tests/test_redis_restart.sh` writes data, restarts the Redis container, and verifies data is still present.

---

## Security Considerations

- **JSON-only serialization** — Pickle is never used (prevents arbitrary code execution, Bandit B301)
- **No hardcoded secrets** — All credentials loaded from environment variables via Pydantic Settings
- **No eval/exec** — Task deserialization is JSON-only
- **DLQ stores exception messages only** — Full tracebacks are omitted because they may contain PII from search queries (LGPD compliance)
- **Kafka dead-letter envelopes preserve raw event payloads** — Consumers should avoid placing sensitive data in `details`; use IDs and minimal error context whenever possible.
- **Redis AOF persistence** — Queue state survives Redis restarts, critical for evidence chain of custody (CPP Art. 158-B)
- **Audit logging** — Every task start, completion, retry, and failure is logged with structured fields (task_name, task_id, timestamp)
