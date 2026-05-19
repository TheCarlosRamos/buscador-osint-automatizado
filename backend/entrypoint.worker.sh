#!/bin/sh
# backend/entrypoint.worker.sh — issue #97
#
# Conditionally starts the Wazuh agent before handing off to celery worker. The
# agent is only started when SIEM_TRANSPORT is set to anything other than
# `noop`, so the default `docker compose up web_crawler_worker_*` flow (no Wazuh stack)
# keeps working unchanged.
#
# When the agent runs, it self-enrolls with the manager named by
# WAZUH_MANAGER (defaults to "wazuh.manager") and tails the application log
# directory. Worker-specific rules (100007 worker_startup, 100008 task_failed,
# plus the pre-existing 100003 unauthorized-network-access rule from issue #30)
# then match structured log events emitted from the Celery worker tasks.

set -eu

mkdir -p \
    "${HF_HOME:-/tmp/hf-cache}" \
    "${HF_HUB_CACHE:-/tmp/hf-cache/hub}" \
    "${SENTENCE_TRANSFORMERS_HOME:-/tmp/hf-cache/sentence-transformers}" \
    "${TRANSFORMERS_CACHE:-/tmp/hf-cache/transformers}" \
    "${XDG_CACHE_HOME:-/tmp/.cache}"
chown -R osint:osint \
    "${HF_HOME:-/tmp/hf-cache}" \
    "${XDG_CACHE_HOME:-/tmp/.cache}" 2>/dev/null || true

if [ "${SIEM_TRANSPORT:-noop}" != "noop" ] && [ -x /var/ossec/bin/wazuh-control ]; then
    if [ -n "${WAZUH_MANAGER:-}" ]; then
        # The wazuh-agent .deb already wrote ossec.conf with the manager
        # hostname from the install-time WAZUH_MANAGER env var. If the
        # operator overrides it at runtime, patch the conf in place.
        sed -i "s|<address>[^<]*</address>|<address>${WAZUH_MANAGER}</address>|g" \
            /var/ossec/etc/ossec.conf || true
    fi

    if [ -n "${WAZUH_AGENT_NAME:-}" ]; then
        # Similarly, override the agent name at runtime if provided.
        # This allows per-worker unique naming (worker-1, worker-2, etc.)
        sed -i "s|<agent_name>[^<]*</agent_name>|<agent_name>${WAZUH_AGENT_NAME}</agent_name>|g" \
            /var/ossec/etc/ossec.conf || true
    fi

    echo "[entrypoint.worker] starting Wazuh agent (SIEM_TRANSPORT=${SIEM_TRANSPORT}, AGENT_NAME=${WAZUH_AGENT_NAME:-worker})"
    /var/ossec/bin/wazuh-control start || \
        echo "[entrypoint.worker] WARNING: wazuh-control start failed; celery continues without agent"
else
    echo "[entrypoint.worker] Wazuh agent disabled (SIEM_TRANSPORT=${SIEM_TRANSPORT:-noop})"
fi

if [ "${WAIT_FOR_POSTGRES:-true}" = "true" ]; then
    echo "[entrypoint.worker] waiting for PostgreSQL (${POSTGRES_HOST:-postgres}:${POSTGRES_PORT:-5432})"
    python - <<'PY'
import os
import socket
import sys
import time

import psycopg

host = os.getenv("POSTGRES_HOST", "postgres")
port = int(os.getenv("POSTGRES_PORT", "5432"))
dbname = os.getenv("POSTGRES_DB", "osint_dev")
user = os.getenv("POSTGRES_USER", "osint")
password = os.getenv("POSTGRES_PASSWORD", "")
timeout = float(os.getenv("WAIT_FOR_POSTGRES_TIMEOUT_SECONDS", "90"))
deadline = time.monotonic() + timeout
last_error = "not attempted"

while True:
    try:
        socket.getaddrinfo(host, port)
        with psycopg.connect(
            host=host,
            port=port,
            dbname=dbname,
            user=user,
            password=password,
            connect_timeout=3,
        ):
            pass
        print("[entrypoint.worker] PostgreSQL is reachable")
        sys.exit(0)
    except Exception as exc:  # noqa: BLE001 - startup probe prints class only
        last_error = f"{exc.__class__.__name__}: {exc}"

    if time.monotonic() >= deadline:
        print(f"[entrypoint.worker] PostgreSQL unavailable after {timeout:.0f}s: {last_error}", file=sys.stderr)
        sys.exit(1)

    time.sleep(2)
PY
fi

if [ "${RUN_STORAGE_BOOTSTRAP:-true}" = "true" ]; then
    echo "[entrypoint.worker] ensuring S3 buckets exist"
    python -c "from storage.bootstrap import ensure_buckets; ensure_buckets()"
fi

# Drop privileges before running celery. The Wazuh agent (if started above)
# runs under its own `wazuh` user, registered by the .deb postinstall.
if id osint >/dev/null 2>&1; then
    exec gosu osint "$@"
fi

exec "$@"
