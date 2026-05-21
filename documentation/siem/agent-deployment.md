# Wazuh Agent Deployment

**Project:** Buscador OSINT Automatizado (PCDF / UnB)
**Last updated:** 2026-05-14

How the Wazuh agent gets into each application container, how it self-enrolls with the manager, and how to verify it's reporting. This file documents patterns added by issues #30 (backend) and #97 (workers) — for the broader integration story see [`README.md`](./README.md).

---

## 1. Where agents run

| Container | Agent installed? | Issue / Status |
|---|---|---|
| `backend` (FastAPI) | ✅ Yes — built into the runtime stage of [`backend/Dockerfile`](../../backend/Dockerfile) | #30 |
| `web_crawler_worker_1` / `web_crawler_worker_2` | ✅ Yes — built into [`backend/Dockerfile.worker`](../../backend/Dockerfile.worker) | #97 |
| `wazuh.manager` itself | n/a — it *is* the manager | — |
| Other infra (`postgres`, `redis`, `kafka`, `vault`, `seaweedfs`) | ❌ No | Out of scope; rules 100001–100008 fire from agent log streams |

Both backend and worker agents follow the same pattern: installed at build time, conditionally started at runtime via `SIEM_TRANSPORT` env var, and self-enrolled with unique agent names.

---

## 2. How the backend's agent self-enrolls

### Install layer (build time)

The agent .deb is downloaded and installed in the runtime stage of [`backend/Dockerfile`](../../backend/Dockerfile), pinned to **4.9.2-1** and selected dynamically for `amd64` vs `arm64`:

```dockerfile
ARG WAZUH_AGENT_VERSION=4.9.2-1
ARG TARGETARCH

RUN arch="${TARGETARCH:-}" \
 && if [ -z "$arch" ]; then arch="$(dpkg --print-architecture)"; fi \
 && case "$arch" in amd64|arm64) ;; *) echo "Unsupported Wazuh agent architecture: $arch" >&2; exit 1 ;; esac \
 && curl -fsSL "https://packages.wazuh.com/4.x/apt/pool/main/w/wazuh-agent/wazuh-agent_${WAZUH_AGENT_VERSION}_${arch}.deb" \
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

## 5. Worker Agent Architecture (issue #97)

The Celery worker containers now have pre-installed Wazuh agents, deployed via `backend/Dockerfile.worker` and `backend/entrypoint.worker.sh`. They follow the same pattern as the backend agent (§2–4 above) with minor customizations for task queues and worker-specific logging.

### 5.1 Build Pattern — `backend/Dockerfile.worker`

Mirrors `backend/Dockerfile` with these differences:

```dockerfile
# Different runtime CMD — executes Celery instead of uvicorn
CMD ["celery", "-A", "src.core.celery_app", "worker", "--queues", "scrapers,evidence,etl", "--loglevel", "info"]

# Uses backend/entrypoint.worker.sh instead of entrypoint.sh
COPY --chown=osint:osint entrypoint.worker.sh ./entrypoint.worker.sh
ENTRYPOINT ["/app/entrypoint.worker.sh"]
```

No other changes — same base image, same Wazuh agent version (4.9.2-1), same unprivileged `osint` user for task execution.

### 5.2 Entrypoint Pattern — `backend/entrypoint.worker.sh`

Identical to `backend/entrypoint.sh` (§2.3) except:

- **Agent name override:** Additionally patches `WAZUH_AGENT_NAME` at runtime via sed on `ossec.conf`, allowing per-worker unique names.
- **Task execution:** Drops to unprivileged user and execs `celery -A src.core.celery_app worker ...` instead of uvicorn.

### 5.3 Deployment — `docker-compose.yml`

Workers are defined under the `siem` profile (issue #97):

```yaml
web_crawler_worker_1:
  build:
    context: ./backend
    dockerfile: Dockerfile.worker
  depends_on:
    postgres: { condition: service_healthy }
    redis: { condition: service_healthy }
    vault: { condition: service_healthy }
    kafka: { condition: service_healthy }
  environment:
    # ... same as backend (postgres, redis, kafka, vault, etc.) ...
    WAZUH_MANAGER: ${WAZUH_MANAGER:-wazuh.manager}
    WAZUH_AGENT_NAME: ${WAZUH_AGENT_NAME_WORKER_1:-worker-1}
    SIEM_TRANSPORT: ${SIEM_TRANSPORT:-noop}
  profiles:
    - siem

web_crawler_worker_2:
  # ... identical to worker_1, but WAZUH_AGENT_NAME_WORKER_2=worker-2 ...
```

Start workers with:

```bash
docker compose --profile siem up web_crawler_worker_1 web_crawler_worker_2
```

### 5.4 Unique Agent Names

Each worker replica must have a distinct `WAZUH_AGENT_NAME` to prevent enrollment collisions. Set via `.env`:

| Env var | Default | Purpose |
|---------|---------|---------|
| `WAZUH_AGENT_NAME_WORKER_1` | `worker-1` | Agent name for first worker replica |
| `WAZUH_AGENT_NAME_WORKER_2` | `worker-2` | Agent name for second worker replica |

If adding more replicas (worker-3, worker-4, etc.), follow the same pattern in both `docker-compose.yml` and `.env.example`.

### 5.5 Scaling — Adding More Workers

To add a 3rd or 4th worker:

1. **Edit `docker-compose.yml`:**
   ```yaml
   web_crawler_worker_3:
     build:
       context: ./backend
       dockerfile: Dockerfile.worker
     # ... copy from worker_1, only change WAZUH_AGENT_NAME line ...
     environment:
       # ... all same env vars ...
       WAZUH_AGENT_NAME: ${WAZUH_AGENT_NAME_WORKER_3:-worker-3}
     profiles:
       - siem
   ```

2. **Edit `.env` (or create in `.env.local` if not committing):**
   ```bash
   WAZUH_AGENT_NAME_WORKER_3=worker-3
   ```

3. **Restart with the new profile:**
   ```bash
   docker compose --profile siem up -d web_crawler_worker_3
   ```

4. **Verify enrollment:**
   ```bash
   curl -k -u "wazuh-wui:${WAZUH_API_PASSWORD}" \
     "https://localhost:55000/agents?status=active&pretty=true" | grep worker-3
   ```

### 5.6 Monitoring — Verifying Worker Agents

In Wazuh dashboard:

```
https://localhost:5601 → Agents
```

Look for agents named `worker-1`, `worker-2`, etc., with status **Active** (green).

### 5.7 Worker-Specific Rules

Workers generate structured log events monitored by rules **100003, 100007, 100008**:

| Rule | Trigger | Level | Purpose |
|------|---------|-------|---------|
| **100007** | Worker startup | 3 (Info) | Audit trail; worker initialized |
| **100008** | Task failure | 7 (Medium) | Debugging; scraper reliability |
| **100003** | Network access anomaly | 14 (Critical) | Security; lateral movement detection |

See [`custom-rules.md`](./custom-rules.md) §2 for full definitions.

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

### Worker agent enrolls but no events appear

- Verify the worker container is actually logging structured JSON events. Check logs:
  ```bash
  docker compose --profile siem logs web_crawler_worker_1 | grep -i "worker_startup\|task_failed"
  ```
  If no events, add logging to your Celery task handlers (see `custom-rules.md` §2.6–2.8 for expected log formats).
- Verify the agent inside the worker container is running:
  ```bash
  docker compose exec web_crawler_worker_1 /var/ossec/bin/wazuh-control status
  ```
- If agent is stopped, the worker was started with `SIEM_TRANSPORT=noop`. Set it to `webhook` or any non-noop value and restart.
