# Wazuh SIEM Integration — Initial Research Report

**Project:** Buscador OSINT Automatizado (PCDF / UnB)
**Group:** 32
**Date:** 2026-04-21
**Status:** Research Phase (pre-implementation of issue #30)

---

## Table of Contents

1. [Wazuh Overview](#1-wazuh-overview)
2. [Feasibility Analysis](#2-feasibility-analysis)
3. [Custom Alert Rules Identified](#3-custom-alert-rules-identified)
4. [Integration Plan](#4-integration-plan)
5. [Incident Response Procedures](#5-incident-response-procedures)
6. [Implementation Timeline](#6-implementation-timeline)
7. [Cost Analysis](#7-cost-analysis)
8. [Where to Start](#8-where-to-start)
9. [Integration Warnings](#9-integration-warnings)

---

## 1. Wazuh Overview

### What is Wazuh?

Wazuh is a free, open-source SIEM (Security Information and Event Management) and XDR (Extended Detection and Response) platform. It collects, aggregates, and analyzes security events from across an infrastructure in real time, triggering alerts based on a configurable ruleset.

### Core Components

| Component | Role |
|-----------|------|
| **Wazuh Manager** | Central engine: receives events from agents, applies rules, generates alerts, manages active responses |
| **Wazuh Indexer** | OpenSearch-based storage backend for alerts and events |
| **Wazuh Dashboard** | Web UI (OpenSearch Dashboards fork) accessible at `https://localhost:5601` |
| **Wazuh Agents** | Lightweight daemons (~50 MB) installed on monitored hosts; forward logs and system events to the manager |

### Fit in the Buscador OSINT Architecture

The project's architecture diagrams (`documentation/diagrams/Diagramas_Buscador_OSINT.md`) already define a `MON["MONITORAMENTO"]` layer with `WAZUH_S` as a first-class component. Wazuh is already designed to monitor:

- `AUTH_SVC` — authentication service (failed login detection)
- `API` — FastAPI application (search audit, unauthorized calls)
- `ORCH` — Celery Beat orchestrator (queue anomalies)
- `PROXY` — Nginx reverse proxy (network access patterns)

Additionally, the `ALERT_OP` component in the ops diagram triggers on security events — Wazuh is the source of those triggers.

---

## 2. Feasibility Analysis

### 2.1 Deployment Model: Docker Compose (Recommended)

The official `wazuh/wazuh-docker` repository provides a production-ready single-node Docker Compose configuration. This is the correct choice for this project because:

- The entire current stack (Redis, PostgreSQL, Vault) is already containerized
- No additional infrastructure provisioning is needed
- Agents can be installed as sidecars or via `docker exec` into existing containers
- The official images are maintained by the Wazuh team and receive security updates

**Docker Compose snippet — Wazuh services to add:**

```yaml
services:
  wazuh.manager:
    image: wazuh/wazuh-manager:4.9.2
    hostname: wazuh.manager
    restart: always
    environment:
      - INDEXER_URL=https://wazuh.indexer:9200
      - INDEXER_USERNAME=admin
      - INDEXER_PASSWORD=${WAZUH_INDEXER_PASSWORD}
      - FILEBEAT_SSL_VERIFICATION_MODE=full
      - SSL_CERTIFICATE_AUTHORITIES=/etc/ssl/root-ca.pem
      - SSL_CERTIFICATE=/etc/ssl/filebeat.pem
      - SSL_KEY=/etc/ssl/filebeat.key
      - API_USERNAME=wazuh-wui
      - API_PASSWORD=${WAZUH_API_PASSWORD}
    deploy:
      resources:
        limits:
          memory: 4g        # Issue requirement: manager capped at 4 GB RAM
    ports:
      - "1514:1514/udp"     # Agent event forwarding
      - "1515:1515/tcp"     # Agent enrollment
      - "55000:55000/tcp"   # Wazuh API
    volumes:
      - wazuh_api_configuration:/var/ossec/api/configuration
      - wazuh_etc:/var/ossec/etc
      - wazuh_logs:/var/ossec/logs
      - wazuh_queue:/var/ossec/queue
      - wazuh_var_multigroups:/var/ossec/var/multigroups
      - wazuh_integrations:/var/ossec/integrations
      - wazuh_active_response:/var/ossec/active-response/bin
      - wazuh_agentless:/var/ossec/agentless
      - wazuh_wodles:/var/ossec/wodles
      # Planned for issue #30, once the repository adds:
      #   infra/wazuh/rules/osint_rules.xml
      # - ./infra/wazuh/rules/osint_rules.xml:/var/ossec/etc/rules/osint_rules.xml:ro
    networks:
      - osint-net

  wazuh.indexer:
    image: wazuh/wazuh-indexer:4.9.2
    hostname: wazuh.indexer
    restart: always
    environment:
      - "OPENSEARCH_JAVA_OPTS=-Xms1g -Xmx1g"
    deploy:
      resources:
        limits:
          memory: 2g
    ports:
      - "9200:9200"
    networks:
      - osint-net

  wazuh.dashboard:
    image: wazuh/wazuh-dashboard:4.9.2
    hostname: wazuh.dashboard
    restart: always
    ports:
      - "5601:5601"         # Dashboard: https://localhost:5601
    environment:
      - INDEXER_USERNAME=admin
      - INDEXER_PASSWORD=${WAZUH_INDEXER_PASSWORD}
      - WAZUH_API_URL=https://wazuh.manager
      - DASHBOARD_USERNAME=kibanaserver
      - DASHBOARD_PASSWORD=${WAZUH_DASHBOARD_PASSWORD}
    deploy:
      resources:
        limits:
          memory: 512m
    networks:
      - osint-net

volumes:
  wazuh_api_configuration:
  wazuh_etc:
  wazuh_logs:
  wazuh_queue:
  wazuh_var_multigroups:
  wazuh_integrations:
  wazuh_active_response:
  wazuh_agentless:
  wazuh_wodles:

networks:
  osint-net:
    external: true          # Shared with existing redis/postgres/vault services
```

> **Note:** Full TLS certificate generation is handled by the `wazuh-certs-generator` container provided in the official repo. Refer to the [Wazuh Docker documentation](https://documentation.wazuh.com/current/deployment-options/docker/wazuh-container.html) for the complete single-node setup.

### 2.2 Resource Requirements

| Component | RAM | CPU | Disk |
|-----------|-----|-----|------|
| Wazuh Manager | 2–4 GB (capped at 4 GB) | 2 vCPU | ~5 GB (logs + queue) |
| Wazuh Indexer (OpenSearch) | 2 GB | 1–2 vCPU | ~10 GB (index storage) |
| Wazuh Dashboard | 512 MB | 0.5 vCPU | Minimal |
| Agent × 5 containers | ~50 MB each | Negligible | Negligible |
| **Total overhead** | **~7 GB** | **~4–5 vCPU** | **~15 GB** |

A development machine with 16 GB RAM can run the full stack. For CI/CD environments, consider running Wazuh only in staging/production.

### 2.3 Compatibility with Current Stack

| Service | Compatibility | Notes |
|---------|--------------|-------|
| Redis 7-alpine | Compatible | Monitor via Prometheus, not direct agent |
| PostgreSQL 16-alpine | Compatible | Requires `pgaudit` extension installation |
| HashiCorp Vault 1.17 | Compatible | Wazuh credentials stored in Vault |
| Celery workers | Compatible | Logs via `structlog` → file → agent |
| FastAPI | Compatible | `structlog` JSON logs natively parseable |
| MinIO | Compatible (complex) | Requires webhook log relay to file |

**Critical host requirement:** OpenSearch requires the Linux kernel parameter `vm.max_map_count=262144`. Add to `/etc/sysctl.conf`:

```bash
# Required for Wazuh Indexer (OpenSearch)
vm.max_map_count=262144
```

Apply without reboot: `sudo sysctl -w vm.max_map_count=262144`

---

## 3. Custom Alert Rules Identified

These map directly to the four required categories in `infra/wazuh/rules/osint_rules.xml`.

### 3.1 Required Rules (from issue #30)

| Category | Trigger Condition | Severity | Rule ID Range |
|----------|------------------|----------|---------------|
| Failed logins | 5+ consecutive failed auth attempts in 10 minutes on the FastAPI auth endpoint | High (level 10) | 100001 |
| Search without inquiry number | API call to `/search` or equivalent without a valid `inquiry_id` field in the request | Medium (level 7) | 100002 |
| Unauthorized network access | Worker container attempts TCP connection to PCDF internal IP ranges (`10.0.0.0/8`, `172.16.0.0/12`) | Critical (level 14) | 100003 |
| Evidence tampering | `PUT` or `DELETE` operation on MinIO evidence bucket outside the authorized ingestion workflow | Critical (level 14) | 100004 |

**Example `osint_rules.xml` skeleton:**

```xml
<!-- infra/wazuh/rules/osint_rules.xml -->
<group name="osint,pcdf,">

  <!-- Rule 100001: Failed login brute-force detection -->
  <rule id="100001" level="10" frequency="5" timeframe="600">
    <if_matched_sid>5503</if_matched_sid>
    <same_source_ip />
    <description>OSINT: 5+ failed authentication attempts in 10 minutes from same IP</description>
    <mitre>
      <id>T1110</id>  <!-- Brute Force -->
    </mitre>
    <group>authentication_failures,pci_dss_10.2.4,gdpr_IV_35.7.d,</group>
  </rule>

  <!-- Rule 100002: Search API called without inquiry reference -->
  <rule id="100002" level="7">
    <decoded_as>json</decoded_as>
    <field name="event">search_request</field>
    <field name="inquiry_id">^$</field>  <!-- empty inquiry_id -->
    <description>OSINT: Search performed without valid inquiry number reference</description>
    <group>osint_compliance,lgpd_audit,</group>
  </rule>

  <!-- Rule 100003: Worker accessing internal PCDF network -->
  <rule id="100003" level="14">
    <decoded_as>json</decoded_as>
    <field name="event">outbound_connection</field>
    <field name="dest_ip">^10\.|^172\.(1[6-9]|2[0-9]|3[01])\.</field>
    <field name="container_role">worker</field>
    <description>OSINT: Worker container attempted unauthorized access to PCDF internal network</description>
    <mitre>
      <id>T1071</id>  <!-- Application Layer Protocol -->
    </mitre>
    <group>network_access,lateral_movement,</group>
  </rule>

  <!-- Rule 100004: Evidence tampering in MinIO -->
  <rule id="100004" level="14">
    <decoded_as>json</decoded_as>
    <field name="event_type">^(PUT|DELETE)$</field>
    <field name="bucket">evidence</field>
    <field name="authorized_workflow">^false$</field>
    <description>OSINT: Unauthorized modification or deletion attempt on evidence bucket</description>
    <mitre>
      <id>T1565</id>  <!-- Data Manipulation -->
    </mitre>
    <group>evidence_integrity,cpp_art158b,chain_of_custody,</group>
  </rule>

</group>
```

### 3.2 Additional OSINT-Specific Rules (recommended)

| Category | Trigger | Severity |
|----------|---------|----------|
| Abnormal queue depth | Celery queue length > 1000 tasks sustained for 5 min (via Prometheus) | Medium |
| Scraper anomaly | Worker making > 500 outbound requests/min to non-whitelisted domains | High |
| PostgreSQL unauthorized access | `pgaudit` logs show SELECT on PII tables by non-service accounts | High |
| Vault secret access anomaly | Repeated secret reads outside normal application startup sequence | High |

---

## 4. Integration Plan

### 4.1 Agent Deployment Targets

| Container | Agent Required | Priority |
|-----------|---------------|----------|
| FastAPI container | Yes — primary acceptance criterion | P0 |
| Celery worker W1 | Yes | P1 |
| Celery worker W2 | Yes | P1 |
| Celery worker W3 | Yes | P1 |
| Celery worker W4 | Yes | P1 |
| PostgreSQL | Optional — `pgaudit` log file monitoring preferred | P2 |
| Redis | No — monitor via Prometheus exporter instead | — |
| Vault | Optional — Vault audit device preferred | P2 |

### 4.2 Log Ingestion Paths

```
FastAPI / Celery workers
    └─► structlog (JSON format)
            └─► /var/log/osint/app.log (volume-mounted)
                    └─► Wazuh Agent (localfile, log_format: json)
                            └─► Wazuh Manager

PostgreSQL 16-alpine
    └─► pgaudit extension → postgresql.conf log_destination=csvlog
            └─► /var/log/postgresql/postgresql.csv
                    └─► Wazuh Agent (localfile, log_format: postgresql_log)
                            └─► Wazuh Manager

MinIO
    └─► Audit webhook target → relay service → /var/log/minio/audit.log
            └─► Wazuh Agent (localfile, log_format: json)
                    └─► Wazuh Manager

Redis
    └─► redis-exporter (Prometheus) → scraped by prometheus-client
            └─► Alert via Prometheus rules (not Wazuh agent)
```

### 4.3 Wazuh Agent Configuration Snippet

Add to `ossec.conf` on each monitored container:

```xml
<ossec_config>
  <client>
    <server>
      <address>wazuh.manager</address>
      <port>1514</port>
      <protocol>udp</protocol>
    </server>
    <enrollment>
      <enabled>yes</enabled>
      <manager_address>wazuh.manager</manager_address>
      <port>1515</port>
    </enrollment>
  </client>

  <!-- FastAPI / Celery structured logs -->
  <localfile>
    <log_format>json</log_format>
    <location>/var/log/osint/app.log</location>
  </localfile>

  <!-- PostgreSQL audit logs (if pgaudit enabled) -->
  <localfile>
    <log_format>postgresql_log</log_format>
    <location>/var/log/postgresql/postgresql.log</location>
  </localfile>

  <!-- MinIO audit logs (if relay configured) -->
  <localfile>
    <log_format>json</log_format>
    <location>/var/log/minio/audit.log</location>
  </localfile>

  <!-- File integrity monitoring on evidence mount -->
  <syscheck>
    <directories check_all="yes" realtime="yes">/mnt/evidence</directories>
    <alert_new_files>yes</alert_new_files>
  </syscheck>
</ossec_config>
```

---

## 5. Incident Response Procedures

### 5.1 Severity Levels and Escalation

| Wazuh Level | Severity | Examples | SLA | Responsible |
|-------------|----------|---------|-----|-------------|
| 1–6 | Low | Informational events, routine scans | Review within 5 days | Dev team |
| 7–9 | Medium | Search without inquiry number, queue anomaly | Review within 24 h | Tech lead |
| 10–12 | High | Brute-force login attempts, scraper anomaly | Response within 4 h | Tech lead + ops |
| 13–15 | Critical | Evidence tampering, unauthorized network access | Immediate response | All + PCDF CISO |

### 5.2 Notification Flow

```
Wazuh Alert (level ≥ 10)
    └─► Wazuh Integrations module
            ├─► Email (critical alerts: CISO + tech lead)
            └─► Webhook (Slack / Teams channel or GitHub issue)
                    └─► On-call engineer acknowledges
                            ├─► If data breach confirmed:
                            │       └─► LGPD Art. 48 — notify ANPD within 72 hours
                            │           └─► Notify affected data subjects
                            └─► Incident ticket created
```

**Wazuh email integration snippet** (`ossec.conf` on manager):

```xml
<integration>
  <name>email</name>
  <hook_url>smtp://mail.example.com</hook_url>
  <alert_format>json</alert_format>
  <level>12</level>   <!-- Only High and Critical -->
  <email_to>security-team@pcdf.gov.br</email_to>
</integration>
```

**Wazuh webhook integration snippet:**

```xml
<integration>
  <name>slack</name>
  <hook_url>${SLACK_WEBHOOK_URL}</hook_url>
  <alert_format>json</alert_format>
  <level>10</level>
</integration>
```

### 5.3 Evidence Quarantine Procedure

On a Critical evidence tampering alert (rule 100004):

1. Wazuh active response triggers a script on the MinIO host
2. Script applies MinIO Object Lock (WORM — Write Once Read Many) to the affected object:
   ```bash
   # active-response/bin/quarantine_evidence.sh
   mc retention set --recursive COMPLIANCE "24h" osint/evidence/"${OBJECT_PATH}"
   mc tag set osint/evidence/"${OBJECT_PATH}" "quarantine=true&alert_id=${ALERT_ID}"
   ```
3. Alert escalated to Critical channel
4. No further writes or deletes are possible until forensic review clears the object
5. Chain-of-custody log entry created (CPP Art. 158-B compliance)

> The quarantine script must be **idempotent** — running it twice on the same object must not corrupt the evidence or the audit trail.

### 5.4 LGPD Art. 48 Compliance Checklist

- [ ] Data breach identified and confirmed
- [ ] Scope of affected personal data documented
- [ ] ANPD notification submitted within 72 hours of confirmation
- [ ] Affected data subjects notified with: nature of incident, data involved, measures taken
- [ ] Incident report filed in audit log with SHA-256 hash of all evidence artifacts
- [ ] Post-incident review scheduled within 30 days

---

## 6. Implementation Timeline

Estimated for 1–2 developers working part-time (university project pace, ~10 h/week).

| Phase | Scope | Effort | Target Week |
|-------|-------|--------|-------------|
| **Phase 1** — Research & local setup | This report + Wazuh single-node stack running locally (no agents) | 3–4 h | Week 1 (now — 21/04) |
| **Phase 2** — First agent | Install agent on FastAPI container; verify active in dashboard; change default credentials | 2–3 h | Week 2 (28/04) |
| **Phase 3** — Log ingestion | Wire `structlog` logs + PostgreSQL `pgaudit` + MinIO audit logs into agents | 4–6 h | Week 2–3 (05/05) |
| **Phase 4** — Custom rules | Write, load, and test all 4 `osint_rules.xml` rule categories in the live environment | 3–4 h | Week 3 (12/05) |
| **Phase 5** — Incident response | Configure webhook/email alerts; write MinIO quarantine active-response script | 3–4 h | Week 3–4 (19/05) |
| **Phase 6** — Validation | Run synthetic failed-login test; confirm alert fires within 60 s; document results | 1–2 h | Week 4 (19/05) |

**Total estimated effort:** 16–23 hours
**Calendar span:** 21/04 → ~19/05/2026 (4 weeks)

> Do not start Phase 4 (custom rules) before Phase 2 (first active agent) is complete. Rules cannot be validated without a live agent sending events.

---

## 7. Cost Analysis

**Wazuh is entirely free and open-source** (Apache 2.0 / GPLv2 licenses).

| Component | Cost |
|-----------|------|
| Wazuh Manager | Free |
| Wazuh Indexer (OpenSearch) | Free |
| Wazuh Dashboard | Free |
| Wazuh Agents (unlimited) | Free |
| Official Docker images (`wazuh-docker`) | Free |
| Development (local machine) | Zero — runs on existing hardware |
| Production/staging server | Only if deploying off local — cost depends on hosting provider |

No licensing fees exist at any tier for the open-source stack. The only real cost is **compute resources** (approximately 7 GB additional RAM on the host).

---

## 8. Where to Start

Follow this exact sequence to avoid wasted effort:

### Step 1 — Run Wazuh locally (no agents yet)

```bash
# Clone the official single-node Wazuh Docker setup
git clone https://github.com/wazuh/wazuh-docker.git -b v4.9.2
cd wazuh-docker/single-node

# Generate certificates (required before first run)
docker compose -f generate-indexer-certs.yml run --rm generator

# Start the stack
docker compose up -d

# Verify dashboard is reachable
open https://localhost:5601
# Default credentials: admin / SecretPassword (change immediately)
```

### Step 2 — Change default credentials

Log into the dashboard and change:
- Dashboard admin password
- Wazuh API password (`wazuh-wui` user)

Do this before any agent enrollment.

### Step 3 — Enroll the FastAPI agent

```bash
# Inside the FastAPI container
arch="$(dpkg --print-architecture)"
curl -so wazuh-agent.deb "https://packages.wazuh.com/4.x/apt/pool/main/w/wazuh-agent/wazuh-agent_4.9.2-1_${arch}.deb"
WAZUH_MANAGER='wazuh.manager' WAZUH_AGENT_NAME='fastapi' dpkg -i wazuh-agent.deb
systemctl start wazuh-agent
```

Verify the agent appears as **Active** in the dashboard before proceeding.

### Step 4 — Proceed with log wiring and rules

Only after Steps 1–3 are complete and stable.

---

## 9. Integration Warnings

These are the known friction points when integrating Wazuh with the existing Buscador OSINT stack. Address each before writing custom rules.

### 9.1 Docker Compose — Network Bridging

Wazuh adds 3 new services that must share a Docker network with the existing `redis`, `postgres`, and `vault` services. Create a shared external network:

```bash
docker network create osint-net
```

Update existing `docker-compose.yml` to attach all services to `osint-net`, then reference it in the Wazuh compose file. Without this, agents cannot reach the manager.

### 9.2 OpenSearch Kernel Parameter (Easy to Miss)

OpenSearch will **silently fail** at startup without this kernel setting:

```bash
# Add to /etc/sysctl.conf (persistent)
vm.max_map_count=262144

# Apply immediately (no reboot needed)
sudo sysctl -w vm.max_map_count=262144
```

This is a host-level setting, not a Docker setting. It will not appear in container logs and the dashboard will simply be unreachable.

### 9.3 Port Conflicts

Wazuh uses the following ports — check against any existing services:

| Port | Protocol | Purpose |
|------|----------|---------|
| 1514 | UDP | Agent event forwarding |
| 1515 | TCP | Agent enrollment |
| 55000 | TCP | Wazuh REST API |
| 9200 | TCP | OpenSearch (indexer) |
| 5601 | TCP | Dashboard |

### 9.4 FastAPI / structlog — Field Name Alignment

`structlog` outputs JSON natively, which Wazuh can parse with `<log_format>json</log_format>`. However, Wazuh rule fields must match the **exact JSON keys** in the log output. Ensure the application logs include structured fields like `event`, `inquiry_id`, `user_id`, and `container_role` so custom rules can match on them.

If application logs currently go only to **stdout** (common in Docker), they must be redirected to a file that the agent monitors:

```python
# In FastAPI startup — add file handler alongside stdout
import structlog, logging

logging.basicConfig(
    handlers=[
        logging.StreamHandler(),                        # stdout (existing)
        logging.FileHandler("/var/log/osint/app.log"),  # file for Wazuh agent
    ]
)
```

### 9.5 PostgreSQL — pgaudit Must Be Installed Manually

`postgres:16-alpine` does **not** include `pgaudit` by default. It must be installed in the container image:

```dockerfile
# Extend the base image
FROM postgres:16-alpine
RUN apk add --no-cache postgresql16-pgaudit
```

Then configure in `postgresql.conf`:

```ini
shared_preload_libraries = 'pgaudit'
pgaudit.log = 'read,write,ddl'
log_destination = 'csvlog'
logging_collector = on
log_directory = '/var/log/postgresql'
```

### 9.6 MinIO — No Native File Log Output (Most Complex Point)

MinIO does not write audit logs to a flat file by default. It sends them via a **webhook or Kafka target**. Two options:

**Option A (recommended):** Configure MinIO audit webhook → small relay service (e.g., a Python Flask endpoint) that writes events to `/var/log/minio/audit.log` → Wazuh agent monitors that file.

**Option B:** Configure MinIO's `MINIO_AUDIT_WEBHOOK_ENDPOINT` to point to a Wazuh custom integration endpoint.

Plan extra time for this integration — it is the most complex piece in the stack.

### 9.7 Redis — Do Not Install an Agent

Redis has no meaningful log structure for Wazuh to parse. Monitor it via the existing `prometheus-client` instrumentation and set Prometheus alerting rules for queue depth anomalies. Installing a Wazuh agent on Redis provides no benefit and adds unnecessary overhead.

### 9.8 LGPD — Wazuh Itself Stores PII

Wazuh events stored in OpenSearch may contain personal data (search queries, user identifiers, IP addresses). Apply retention policies to the OpenSearch index:

- Development: 30-day index rollover
- Production: align with LGPD data minimization policy (recommended: 90 days, then anonymize or delete)

Configure index lifecycle management (ILM) in OpenSearch before going to production.

### 9.9 Evidence Integrity — Quarantine Script Must Be Idempotent

The MinIO quarantine active-response script (triggered by rule 100004) must:
- Check if the object is already locked before applying WORM
- Never overwrite or delete the original object
- Append to the chain-of-custody log, not replace it
- Return exit code 0 even if the object is already quarantined (prevents Wazuh from retrying destructively)

---

## 10. Implementation TODOs

The following phases must be completed to fully operationalize the Wazuh integration.
Each phase maps directly to the effort estimates and target weeks in [Section 6 — Implementation Timeline](#6-implementation-timeline).

| # | Phase | Scope | Responsible |
|---|-------|-------|-------------|
| 1 | **Phase 1** — Research & local setup | Wazuh single-node stack running locally (no agents) | |
| 2 | **Phase 2** — First agent | Install agent on FastAPI container; verify active in dashboard; change default credentials | |
| 3 | **Phase 3** — Log ingestion | Wire `structlog` logs + PostgreSQL `pgaudit` + MinIO audit logs into agents | |
| 4 | **Phase 4** — Custom rules | Write, load, and test all 4 `osint_rules.xml` rule categories in the live environment | |
| 5 | **Phase 5** — Incident response | Configure webhook/email alerts; write MinIO quarantine active-response script | |
| 6 | **Phase 6** — Validation | Run synthetic failed-login test; confirm alert fires within 60 s; document results | |

---

## References

- [Wazuh Official Documentation](https://documentation.wazuh.com/current/)
- [wazuh/wazuh-docker — Single Node](https://github.com/wazuh/wazuh-docker)
- [Wazuh Custom Rules Guide](https://documentation.wazuh.com/current/user-manual/ruleset/custom.html)
- [Wazuh Active Response](https://documentation.wazuh.com/current/user-manual/capabilities/active-response/)
- [pgaudit Extension](https://github.com/pgaudit/pgaudit)
- [MinIO Audit Logging](https://min.io/docs/minio/linux/operations/monitoring/minio-logging.html)
- [LGPD Art. 48 — Incidentes de Segurança](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm)
- [CPP Art. 158-B — Cadeia de Custódia](https://www.planalto.gov.br/ccivil_03/decreto-lei/del3689.htm)
- `documentation/diagrams/Diagramas_Buscador_OSINT.md` — monitoring layer
- `documentation/analysis/Projeto_02_Buscador_OSINT_Analise.md` — section 6.2.6
