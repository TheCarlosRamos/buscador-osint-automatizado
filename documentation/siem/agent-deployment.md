# Wazuh Agent Deployment

**Project:** Buscador OSINT Automatizado (PCDF / UnB)
**Last updated:** 2026-05-01

How the Wazuh agent gets into each application container, how it self-enrolls with the manager, and how to verify it's reporting. This file documents the *new* bits added by issue #30 — for the broader integration story see [`README.md`](./README.md).

---

## 1. Where agents run

| Container | Agent installed? | Issue / Status |
|---|---|---|
| `backend` (FastAPI) | ✅ Yes — built into the runtime stage of [`backend/Dockerfile`](../../backend/Dockerfile) | #30 (this PR) |
| Celery worker / `web_crawlers_` | ⏳ Deferred | #97 — blocked on a unified worker Dockerfile |
| `wazuh.manager` itself | n/a — it *is* the manager | — |
| Other infra (`postgres`, `redis`, `seaweedfs`, etc.) | ❌ No | Not in scope; rules 100001–100005 fire from the backend log stream |

When #97 lands, the worker containers will mirror the backend pattern below — agent install in the Dockerfile, conditional start via an entrypoint script, enrollment via env vars.

---

## 2. How the backend's agent self-enrolls

### Install layer (build time)

The agent .deb is downloaded and installed in the runtime stage of [`backend/Dockerfile`](../../backend/Dockerfile), pinned to **4.9.2-1**:

```dockerfile
ARG WAZUH_AGENT_VERSION=4.9.2-1

RUN curl -fsSL "https://packages.wazuh.com/4.x/apt/pool/main/w/wazuh-agent/wazuh-agent_${WAZUH_AGENT_VERSION}_amd64.deb" \
        -o /tmp/wazuh-agent.deb \
 && WAZUH_MANAGER='wazuh.manager' WAZUH_AGENT_NAME='fastapi' \
        dpkg -i /tmp/wazuh-agent.deb \
 && rm -f /tmp/wazuh-agent.deb
```

The `WAZUH_MANAGER` and `WAZUH_AGENT_NAME` env vars at install time are read by the .deb postinstall script and written into `/var/ossec/etc/ossec.conf`. They can be overridden at runtime — see below.

### Conditional start (runtime)

The agent is **dormant by default**. [`backend/entrypoint.sh`](../../backend/entrypoint.sh) checks `SIEM_TRANSPORT`:

| `SIEM_TRANSPORT` | Agent state | Auth flow |
|---|---|---|
| `noop` (default) | Not started | Works; no events surface to Wazuh |
| `webhook` (or anything else) | Started before uvicorn | Works; lockout events surface via the agent + via webhook |

The script also patches the manager hostname in `ossec.conf` if `WAZUH_MANAGER` was overridden at runtime, then drops to the unprivileged `osint` user before exec'ing `uvicorn`.

### Enrollment (first start)

On first start, the agent reaches out to the manager on **TCP/1515** (enrollment) and registers itself with the configured `WAZUH_AGENT_NAME` (default: `fastapi`). After enrollment the agent forwards events on **UDP/1514**. Both ports are exposed on the manager service in [`docker-compose.yml`](../../docker-compose.yml) under the `siem` profile.

---

## 3. Configuration

| Env var | Default | Purpose |
|---|---|---|
| `SIEM_TRANSPORT` | `noop` | Anything other than `noop` starts the agent |
| `WAZUH_MANAGER` | `wazuh.manager` | Hostname / IP of the manager (matches the compose service name) |
| `WAZUH_AGENT_NAME` | `fastapi` | Registered name in the dashboard (override per-environment if running multiple backends) |

Set these in `.env` (see [`.env.example`](../../.env.example)).

---

## 4. Verification

### Agent appears Active in the dashboard

```
https://localhost:5601 → Wazuh → Agents
```

Look for `fastapi` with status **Active** (green) and a `Last keep alive` within the last few minutes.

### Via the manager REST API

```bash
curl -k -u "wazuh-wui:${WAZUH_API_PASSWORD}" \
  "https://localhost:55000/agents?status=active&pretty=true"
```

Should return a JSON array including the `fastapi` agent.

### Tail the agent's own log inside the backend

```bash
docker compose exec backend tail -f /var/ossec/logs/ossec.log
```

Healthy lines look like:

```
... ossec-agentd: INFO: (1410): Reading authentication keys file.
... ossec-agentd: INFO: Connected to the server (...)
```

### Trigger a synthetic event

```bash
./infra/wazuh/tests/synthetic_lockout.sh
```

Should exit **0** within 60 seconds — see the script header for env-var overrides.

---

## 5. Adding a worker agent (future, #97)

When the worker Dockerfile lands:

1. Copy the agent install + entrypoint pattern from `backend/`.
2. Use a distinct `WAZUH_AGENT_NAME` per worker replica (`worker-1`, `worker-2`, ...) so they don't collide on enrollment.
3. Add the worker(s) to the `siem` profile in `docker-compose.yml`.
4. Update §1 of this file with the rolled-out coverage.

---

## 6. Troubleshooting

### Agent shows "Disconnected" or "Never connected"

```bash
# Inside the backend container:
docker compose exec backend curl -sk https://wazuh.manager:55000
docker compose exec backend tail -100 /var/ossec/logs/ossec.log
```

Common causes:
- `wazuh.manager` hostname not resolvable — check both containers are on the same Docker network (default project network when both are launched by the same `docker compose ... up`).
- Manager just restarted with a fresh enrollment store — re-enroll by removing the agent's local key and restarting:
  ```bash
  docker compose exec backend /var/ossec/bin/manage_agents -r 000  # remove stale registration
  docker compose restart backend
  ```
- Port 1514/UDP or 1515/TCP blocked by the host firewall — verify with `nc -uvz localhost 1514`.

### Agent runs but `account_locked` events don't surface

- Check the agent is tailing the application log file. Default Wazuh agent watches syslog; structured logs from `structlog` go to **stdout**, which Docker captures but Wazuh agent does **not** ingest by default.
- Workaround until log-routing is finalized: trigger the alert via the webhook transport instead — see [`webhook-relay.md`](./webhook-relay.md).
