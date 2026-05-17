# syntax=docker/dockerfile:1.7
#
# Slim worker image — issue #23. <400MB target. requests/httpx scrapers only;
# browser-fallback plugins (Google, Instagram, TikTok, Facebook) run on the
# headed variant defined in ``workers/Dockerfile.headed``.
#
# Build context is the repo root so the cross-package ``shared/`` tree is
# reachable for the install step. See ``docker-compose.yml`` workers service.

FROM python:3.12-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /build

RUN apt-get update \
 && apt-get install -y --no-install-recommends gcc \
 && rm -rf /var/lib/apt/lists/*

COPY shared /shared
COPY workers/pyproject.toml /build/workers/pyproject.toml
COPY workers /build/workers

RUN python -m pip install --upgrade pip \
 && python -m pip install /shared \
 && python -m pip install /build/workers


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

# Non-root runtime user (issue #23): UID 1000, no shell, no home write.
RUN groupadd --system --gid 1000 appgroup \
 && useradd --system --uid 1000 --gid appgroup --no-create-home --shell /usr/sbin/nologin appuser \
 && mkdir -p /tmp/output \
 && chown -R appuser:appgroup /tmp/output

COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

COPY --chown=appuser:appgroup workers /app/workers
COPY --chown=appuser:appgroup shared /app/shared
COPY --chown=appuser:appgroup workers/entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

USER appuser

# Default queue is ``scrapers`` (slim plugins). The headed variant overrides
# this to ``scrapers-headed`` via WORKER_QUEUES.
ENV WORKER_CONCURRENCY=2 \
    WORKER_QUEUES=scrapers \
    WORKER_LOGLEVEL=info

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["celery", "-A", "workers.celery_app", "worker"]
