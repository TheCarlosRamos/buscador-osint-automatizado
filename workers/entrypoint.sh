#!/bin/sh
# workers/entrypoint.sh — issue #23
#
# Single binary entry point: dispatches the celery worker with concurrency
# and queue list resolved from env vars. Defaults match ``workers/Dockerfile``
# (slim, queue=scrapers); the headed image overrides WORKER_QUEUES.

set -eu

CONCURRENCY="${WORKER_CONCURRENCY:-2}"
QUEUES="${WORKER_QUEUES:-scrapers}"
LOGLEVEL="${WORKER_LOGLEVEL:-info}"

# Optional resource backstops for RAM-heavy headed (Chromium) workers (#375).
# Unset by default so the slim worker behaves exactly as before. When set:
#   WORKER_MAX_MEMORY_PER_CHILD — recycle the prefork child (KB) after a
#       browser leaks memory, reclaiming it for the next task.
#   WORKER_SOFT_TIME_LIMIT / WORKER_TIME_LIMIT — free the slot if a browser
#       hangs instead of pinning the (single) headed worker forever.
EXTRA_ARGS=""
if [ -n "${WORKER_MAX_MEMORY_PER_CHILD:-}" ]; then
    EXTRA_ARGS="${EXTRA_ARGS} --max-memory-per-child=${WORKER_MAX_MEMORY_PER_CHILD}"
fi
if [ -n "${WORKER_SOFT_TIME_LIMIT:-}" ]; then
    EXTRA_ARGS="${EXTRA_ARGS} --soft-time-limit=${WORKER_SOFT_TIME_LIMIT}"
fi
if [ -n "${WORKER_TIME_LIMIT:-}" ]; then
    EXTRA_ARGS="${EXTRA_ARGS} --time-limit=${WORKER_TIME_LIMIT}"
fi

echo "[entrypoint] starting celery worker (queues=${QUEUES} concurrency=${CONCURRENCY} loglevel=${LOGLEVEL}${EXTRA_ARGS:+ extra:${EXTRA_ARGS}})"

# shellcheck disable=SC2086  # EXTRA_ARGS is intentionally word-split into flags
exec "$@" \
    --queues="${QUEUES}" \
    --concurrency="${CONCURRENCY}" \
    --loglevel="${LOGLEVEL}" \
    ${EXTRA_ARGS}
