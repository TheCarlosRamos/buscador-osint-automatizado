# syntax=docker/dockerfile:1.7

FROM python:3.12-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_NO_CACHE_DIR=0 \
    PIP_PREFER_BINARY=1 \
    PIP_RETRIES=8 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        build-essential \
        gcc \
        libpq-dev \
 && rm -rf /var/lib/apt/lists/*

# Build context is the repo root (see docker-compose.yml backend.build.context: .)
# so ``shared/`` is reachable for the ``pip install`` step. The cross-package
# shared/ tree (issues #23, #24) hosts BaseScraperTask + VaultClient consumed
# by both backend and workers and must be installed before backend itself.
COPY shared /shared
COPY backend/pyproject.toml ./
COPY backend/src ./src

# sentence-transformers pulls torch; PyPI default on aarch64 pulls large
# NVIDIA CUDA wheels, so pin torch to the CPU index before installing the app.
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
RUN --mount=type=cache,target=/root/.cache/pip \
    set -eu; \
    retry() { \
        attempts="$1"; shift; \
        n=1; \
        while true; do \
            "$@" && break; \
            if [ "$n" -ge "$attempts" ]; then \
                return 1; \
            fi; \
            echo "Command failed, retrying ($n/$attempts): $*" >&2; \
            sleep "$((n * 5))"; \
            n=$((n + 1)); \
        done; \
    }; \
    retry 3 python -m pip install --upgrade pip; \
    retry 3 python -m pip install /shared; \
    retry 3 python -m pip install torch --index-url "${TORCH_INDEX_URL}"; \
    retry 3 python -m pip install .

RUN --mount=type=cache,target=/root/.cache/pip \
    set -eu; \
    retry() { \
        attempts="$1"; shift; \
        n=1; \
        while true; do \
            "$@" && break; \
            if [ "$n" -ge "$attempts" ]; then \
                return 1; \
            fi; \
            echo "Command failed, retrying ($n/$attempts): $*" >&2; \
            sleep "$((n * 5))"; \
            n=$((n + 1)); \
        done; \
    }; \
    retry 3 python -m spacy download pt_core_news_sm


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    HF_HOME=/tmp/hf-cache \
    HF_HUB_CACHE=/tmp/hf-cache/hub \
    SENTENCE_TRANSFORMERS_HOME=/tmp/hf-cache/sentence-transformers \
    TRANSFORMERS_CACHE=/tmp/hf-cache/transformers \
    XDG_CACHE_HOME=/tmp/.cache

ARG INSTALL_WAZUH_AGENT=false
ARG WAZUH_AGENT_VERSION=4.9.2-1
ARG TARGETARCH

WORKDIR /app

# Runtime apt deps. Wazuh is opt-in at build time because the default local
# stack runs with SIEM_TRANSPORT=noop and should not depend on the external
# Wazuh package repository being reachable.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        curl \
        libpq5 \
        gosu \
 && if [ "${INSTALL_WAZUH_AGENT}" = "true" ]; then \
        apt-get install -y --no-install-recommends gnupg lsb-release; \
        arch="${TARGETARCH:-}"; \
        if [ -z "$arch" ]; then arch="$(dpkg --print-architecture)"; fi; \
        case "$arch" in amd64|arm64) ;; *) echo "Unsupported Wazuh agent architecture: $arch" >&2; exit 1 ;; esac; \
        curl -fsSL "https://packages.wazuh.com/4.x/apt/pool/main/w/wazuh-agent/wazuh-agent_${WAZUH_AGENT_VERSION}_${arch}.deb" \
          -o /tmp/wazuh-agent.deb; \
        WAZUH_MANAGER='wazuh.manager' WAZUH_AGENT_NAME='fastapi' \
          dpkg -i /tmp/wazuh-agent.deb; \
        rm -f /tmp/wazuh-agent.deb; \
        apt-get purge -y --auto-remove gnupg lsb-release; \
    fi \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system osint \
 && useradd --system --gid osint --home-dir /app --shell /usr/sbin/nologin osint \
 && mkdir -p /tmp/hf-cache/hub /tmp/hf-cache/sentence-transformers /tmp/hf-cache/transformers /tmp/.cache \
 && chown -R osint:osint /tmp/hf-cache /tmp/.cache

COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

COPY --chown=osint:osint backend/src ./src
COPY --chown=osint:osint backend/database ./database
# storage/ é importado como pacote top-level (`from storage.services import ...`)
# por src/dossier/service.py, src/evidence/service.py, src/coleta/service.py e
# src/queue/{tasks,etl_tasks}.py. Sem este COPY, o backend não levanta.
COPY --chown=osint:osint backend/storage ./storage
COPY --chown=osint:osint backend/migrations ./migrations
COPY --chown=osint:osint backend/alembic.ini ./alembic.ini
COPY --chown=osint:osint backend/entrypoint.sh ./entrypoint.sh
RUN chmod +x ./entrypoint.sh

# The Wazuh agent must run as root to bind 1514/udp etc.; entrypoint drops
# to the unprivileged `osint` user before starting uvicorn (see entrypoint.sh).
USER root

ENV WAZUH_MANAGER=wazuh.manager \
    WAZUH_AGENT_NAME=fastapi \
    SIEM_TRANSPORT=noop

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS http://localhost:8000/health || exit 1

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
