# Wazuh SIEM Integration Guide

**Project:** Buscador OSINT Automatizado (PCDF / UnB)
**Stack version:** Wazuh 4.9.2
**Last updated:** 2026-05-01

---

## Table of Contents

1. [Overview](#1-overview)
2. [Prerequisites](#2-prerequisites)
3. [Starting the Wazuh Stack](#3-starting-the-wazuh-stack)
4. [Dashboard Access](#4-dashboard-access)
5. [Verifying Agent Connections](#5-verifying-agent-connections)
6. [Directory Layout](#6-directory-layout)
7. [Troubleshooting](#7-troubleshooting)
8. [Reference Links](#8-reference-links)

---

## 1. Overview

Wazuh is the SIEM (Security Information and Event Management) component of the Buscador OSINT stack. It collects security events from all application containers, evaluates them against custom rules, and generates alerts for the OSINT-specific threat categories defined by issue #30.

### Components deployed

| Container | Image | Role |
|-----------|-------|------|
| `wazuh.manager` | `wazuh/wazuh-manager:4.9.2` | Event engine, rule evaluation, active responses |
| `wazuh.indexer` | `wazuh/wazuh-indexer:4.9.2` | OpenSearch-based alert storage |
| `wazuh.dashboard` | `wazuh/wazuh-dashboard:4.9.2` | Web UI for alert review and investigation |

Agents run inside monitored containers (FastAPI, Celery workers) and forward structured logs to the manager.

---

## 2. Prerequisites

### Hardware

| Resource | Minimum |
|----------|---------|
| RAM | 16 GB (Wazuh adds ~7 GB overhead to the existing stack) |
| Disk | 15 GB free for index storage and logs |
| CPU | 4–5 additional vCPU |

### Software

- Docker Engine ≥ 24 with Compose V2 (`docker compose`)
- `mc` (MinIO Client) — required for the evidence quarantine active-response script

### Host kernel parameter (Linux only — required before first run)

OpenSearch will fail silently at startup without this setting:

```bash
# Persistent — add to /etc/sysctl.conf
vm.max_map_count=262144

# Apply immediately without reboot
sudo sysctl -w vm.max_map_count=262144
```

### Docker network

All Wazuh services share the `osint-net` Docker network with the existing `redis`, `postgres`, and `vault` services. Create it once if it does not already exist:

```bash
docker network create osint-net
```

Then add `osint-net` to the `networks` section of each existing service in the root `docker-compose.yml`.

---

## 3. Starting the Wazuh Stack

### Step 1 — One-time setup (TLS certs + indexer/dashboard config)

Wazuh requires TLS between the manager, indexer, and dashboard, plus a few YAML config files at fixed paths. The full procedure is documented at [`../../infra/wazuh/SETUP.md`](../../infra/wazuh/SETUP.md). Run it once on each machine.

The generated assets land under `infra/wazuh/config/` and are gitignored — every operator runs the setup on their own host.

### Step 2 — Set required environment variables

Copy `.env.example` → `.env` (if you haven't already) and override the three Wazuh passwords with strong values:

```bash
WAZUH_INDEXER_PASSWORD=<strong-password>
WAZUH_API_PASSWORD=<strong-password>
WAZUH_DASHBOARD_PASSWORD=<strong-password>
SLACK_WEBHOOK_URL=<webhook-url>     # Optional — for alert notifications
```

> The defaults in `.env.example` match the official Wazuh single-node defaults so the stack boots on the first try; **change them before any non-development use**. See [`../../infra/wazuh/SETUP.md`](../../infra/wazuh/SETUP.md) §4 for the password-hash regeneration step if you change `WAZUH_INDEXER_PASSWORD`.

### Step 3 — Start the SIEM profile

The Wazuh services are gated behind a Docker Compose profile so the default `docker compose up` stays light. Opt in:

```bash
# From the project root
docker compose --profile siem up -d

# Monitor startup logs (indexer takes ~60 seconds on first run)
docker compose logs -f wazuh.indexer wazuh.manager
```

Look for the log line `Wazuh started` in `wazuh.manager` before proceeding.

### Step 4 — Change default credentials

Immediately after the first successful start, change all default passwords via the dashboard at `https://localhost:5601`. See [Dashboard Access](#4-dashboard-access).

### Step 5 — Enroll the first agent (FastAPI container)

The Wazuh agent is **already installed** inside the backend container (see `backend/Dockerfile`) and self-enrolls on startup. To enable it, set `SIEM_TRANSPORT` to anything other than `noop` in `.env`:

```bash
# In .env
SIEM_TRANSPORT=webhook
SIEM_WEBHOOK_URL=https://wazuh.manager:55000/security_events  # or your relay

docker compose up -d backend
docker compose logs backend | grep -E '(starting Wazuh|wazuh-control)'
```

Then verify the agent appears as **Active** in the dashboard under **Wazuh → Agents** with a recent keep-alive timestamp. The hostname will be `fastapi` (set via the `WAZUH_AGENT_NAME` env var). For the wiring details — what events the agent forwards, where the webhook fires, what to verify locally — see [`agent-deployment.md`](./agent-deployment.md) and [`webhook-relay.md`](./webhook-relay.md).

### Step 6 — Custom rules are mounted automatically

`infra/wazuh/rules/osint_rules.xml` (issue #30) is mounted read-only into `wazuh.manager` at `/var/ossec/etc/rules/osint_rules.xml` by `docker-compose.yml`. After editing the rules file, reload without restarting the container:

```bash
docker exec wazuh.manager /var/ossec/bin/wazuh-control reload
```

See [`custom-rules.md`](./custom-rules.md) for the full rules reference.

---

## 4. Dashboard Access

| Property | Value |
|----------|-------|
| URL | `https://localhost:5601` |
| Default username | `admin` |
| Default password | `SecretPassword` — **change on first login** |

The dashboard uses a self-signed TLS certificate by default. Your browser will show a certificate warning; this is expected in development. Accept the exception to proceed.

### First-login checklist

- [ ] Change the `admin` password under **Security → Internal Users**
- [ ] Change the `wazuh-wui` API user password under **Security → Internal Users**
- [ ] Change the `kibanaserver` dashboard password
- [ ] Confirm the Wazuh plugin shows at least one connected agent

---

## 5. Verifying Agent Connections

### Via the dashboard

1. Open `https://localhost:5601`
2. Navigate to **Wazuh → Agents**
3. All enrolled agents should show status **Active** with a green indicator
4. Click an agent to see its last keep-alive timestamp and monitored log files

### Via the Wazuh REST API

```bash
# List all agents and their status
curl -k -u wazuh-wui:<API_PASSWORD> \
  https://localhost:55000/agents?pretty=true

# Filter for disconnected agents only
curl -k -u wazuh-wui:<API_PASSWORD> \
  "https://localhost:55000/agents?status=disconnected&pretty=true"
```

### Via the manager container

```bash
# Check agent registration store
docker exec wazuh.manager /var/ossec/bin/wazuh-control status

# View agent connection log
docker exec wazuh.manager tail -100 /var/ossec/logs/ossec.log | grep "Agent"
```

Expected agent list once fully deployed:

| Agent Name | Container | Priority |
|------------|-----------|----------|
| `fastapi` | FastAPI application | P0 |
| `worker-1` | Celery worker W1 | P1 |
| `worker-2` | Celery worker W2 | P1 |
| `worker-3` | Celery worker W3 | P1 |
| `worker-4` | Celery worker W4 | P1 |

---

## 6. Directory Layout

```
infra/
└── wazuh/
    ├── SETUP.md                 # One-time TLS / indexer-config / passwords procedure
    ├── config/                  # Gitignored — TLS certs + indexer/dashboard YAML (per-host)
    ├── rules/
    │   └── osint_rules.xml      # Custom OSINT alert rules (volume-mounted into manager)
    └── tests/
        └── synthetic_lockout.sh # End-to-end check that rule 100005 fires within 60 s

documentation/
└── siem/
    ├── README.md                # This file — integration guide
    ├── custom-rules.md          # Rule descriptions, triggers, and how to add new rules
    ├── dashboard-guide.md       # Dashboard navigation and alert investigation
    ├── incident-response.md     # Severity classification and response procedures
    ├── agent-deployment.md      # How the FastAPI container's agent self-enrolls
    ├── webhook-relay.md         # SIEM_TRANSPORT=webhook config and failure modes (#83)
    └── research/
        └── WAZUH_SIEM_RESEARCH.md   # Full research report and implementation TODO table (§10)
```

The rules file path inside the manager container is `/var/ossec/etc/rules/osint_rules.xml`.

---

## 7. Troubleshooting

### Dashboard unreachable at `https://localhost:5601`

Most common cause: OpenSearch indexer failed to start due to missing kernel parameter.

```bash
# Check if vm.max_map_count is set correctly
sysctl vm.max_map_count
# Expected: vm.max_map_count = 262144

# If not set, apply immediately:
sudo sysctl -w vm.max_map_count=262144

# Then restart the indexer
docker compose restart wazuh.indexer
```

### Indexer starts but dashboard shows "Unable to connect"

The dashboard connects to the indexer on port 9200. Check network connectivity:

```bash
docker exec wazuh.dashboard curl -sk https://wazuh.indexer:9200/_cluster/health
# Expected: {"status":"green"} or {"status":"yellow"}
```

If this fails, the `osint-net` Docker network may not be properly configured.

### Agent shows as "Disconnected" or "Never connected"

```bash
# Check if the agent can reach the manager
docker exec <agent-container> curl -sk https://wazuh.manager:55000
# Should return a JSON response from the Wazuh API

# Check agent logs
docker exec <agent-container> tail -50 /var/ossec/logs/ossec.log
```

Common causes:
- Manager hostname `wazuh.manager` not resolvable — ensure all containers are on `osint-net`
- Agent enrolled against a different manager IP (re-enroll if manager was recreated)
- Port 1514/UDP or 1515/TCP blocked by host firewall

### Custom rules not firing

```bash
# Test rule syntax before reloading
docker exec wazuh.manager /var/ossec/bin/wazuh-logtest

# Verify the rules file was loaded
docker exec wazuh.manager grep -r "osint_rules" /var/ossec/logs/ossec.log
```

See [`custom-rules.md`](./custom-rules.md) for field alignment requirements.

### Port conflicts

Wazuh uses the following ports — verify no conflicts with existing services:

| Port | Protocol | Service |
|------|----------|---------|
| 1514 | UDP | Agent event forwarding |
| 1515 | TCP | Agent enrollment |
| 55000 | TCP | Wazuh REST API |
| 9200 | TCP | OpenSearch indexer |
| 5601 | TCP | Dashboard |

---

## 8. Reference Links

| Resource | URL |
|----------|-----|
| Wazuh Official Documentation | https://documentation.wazuh.com/current/ |
| Wazuh Docker Single-Node Deployment | https://documentation.wazuh.com/current/deployment-options/docker/wazuh-container.html |
| wazuh-docker GitHub Repository | https://github.com/wazuh/wazuh-docker |
| Wazuh REST API Reference | https://documentation.wazuh.com/current/user-manual/api/reference.html |
| Wazuh Custom Rules Guide | https://documentation.wazuh.com/current/user-manual/ruleset/custom.html |
| Wazuh Active Response | https://documentation.wazuh.com/current/user-manual/capabilities/active-response/ |
| OpenSearch Index Lifecycle Management | https://opensearch.org/docs/latest/im-plugin/ism/index/ |
| pgaudit Extension | https://github.com/pgaudit/pgaudit |
| MinIO Audit Logging | https://min.io/docs/minio/linux/operations/monitoring/minio-logging.html |
| LGPD Art. 48 — Incidentes de Segurança | https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm |
| CPP Art. 158-B — Cadeia de Custódia | https://www.planalto.gov.br/ccivil_03/decreto-lei/del3689.htm |
| Internal research report + implementation TODOs (§10) | `documentation/siem/research/WAZUH_SIEM_RESEARCH.md` |
| Project architecture diagrams | `documentation/diagrams/Diagramas_Buscador_OSINT.md` |
| Security requirements analysis | `documentation/analysis/Projeto_02_Buscador_OSINT_Analise.md` §6.2.6 |
