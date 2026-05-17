#!/bin/sh
# backend/entrypoint.sh — issue #30
#
# Conditionally starts the Wazuh agent before handing off to uvicorn. The
# agent is only started when SIEM_TRANSPORT is set to anything other than
# `noop`, so the default `docker compose up backend` flow (no Wazuh stack)
# keeps working unchanged.
#
# When the agent runs, it self-enrolls with the manager named by
# WAZUH_MANAGER (defaults to "wazuh.manager") and tails the application log
# directory. Rule 100005 in infra/wazuh/rules/osint_rules.xml then matches
# the structured `account_locked` event emitted from
# backend/src/observability/wazuh.py.

set -eu

if [ "${SIEM_TRANSPORT:-noop}" != "noop" ] && [ -x /var/ossec/bin/wazuh-control ]; then
    if [ -n "${WAZUH_MANAGER:-}" ]; then
        # The wazuh-agent .deb already wrote ossec.conf with the manager
        # hostname from the install-time WAZUH_MANAGER env var. If the
        # operator overrides it at runtime, patch the conf in place.
        sed -i "s|<address>[^<]*</address>|<address>${WAZUH_MANAGER}</address>|g" \
            /var/ossec/etc/ossec.conf || true
    fi

    echo "[entrypoint] starting Wazuh agent (SIEM_TRANSPORT=${SIEM_TRANSPORT})"
    /var/ossec/bin/wazuh-control start || \
        echo "[entrypoint] WARNING: wazuh-control start failed; auth flow continues without agent"
else
    echo "[entrypoint] Wazuh agent disabled (SIEM_TRANSPORT=${SIEM_TRANSPORT:-noop})"
fi

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    echo "[entrypoint] running database migrations"
    alembic upgrade head
fi

if [ "${RUN_STORAGE_BOOTSTRAP:-true}" = "true" ]; then
    echo "[entrypoint] ensuring S3 buckets exist"
    python -c "from storage.bootstrap import ensure_buckets; ensure_buckets()"
fi

# Drop privileges before running uvicorn. The Wazuh agent (if started above)
# runs under its own `wazuh` user, registered by the .deb postinstall.
#
# Anteriormente usávamos `su -s /bin/sh osint -c "$(printf '%q ' "$@")"` —
# `%q` é bash-ism, e o /bin/sh do python:3.12-slim é dash, que imprime `%q`
# literal e quebra o boot (issue da PR k8s). `gosu` faz o mesmo drop sem
# precisar reconstruir argv: troca de UID e exec direto, sem subshell.
if id osint >/dev/null 2>&1; then
    exec gosu osint "$@"
fi

exec "$@"
