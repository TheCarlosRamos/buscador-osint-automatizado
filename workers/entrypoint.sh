#!/bin/sh
# workers/entrypoint.sh — issue #23
#
# Single binary entry point: dispatches the celery worker with concurrency
# and queue list resolved from env vars. Defaults match ``workers/Dockerfile``
# (slim, queue=scrapers); the headed image overrides WORKER_QUEUES.

set -eu

CONCURRENCY="${WORKER_CONCURRENCY:-4}"
QUEUES="${WORKER_QUEUES:-scrapers}"
LOGLEVEL="${WORKER_LOGLEVEL:-info}"

echo "[entrypoint] starting celery worker (queues=${QUEUES} concurrency=${CONCURRENCY} loglevel=${LOGLEVEL})"

exec "$@" \
    --queues="${QUEUES}" \
    --concurrency="${CONCURRENCY}" \
    --loglevel="${LOGLEVEL}"
