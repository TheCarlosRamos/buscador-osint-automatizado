# Dashboard Usage Guide

**Project:** Buscador OSINT Automatizado (PCDF / UnB)
**Dashboard:** Wazuh 4.9.2 (OpenSearch Dashboards)
**URL:** `https://localhost:5601`
**Last updated:** 2026-04-22

---

## Table of Contents

1. [Accessing the Dashboard](#1-accessing-the-dashboard)
2. [Home — Overview Panel](#2-home--overview-panel)
3. [Viewing Active Alerts](#3-viewing-active-alerts)
4. [Alert Detail View](#4-alert-detail-view)
5. [Filtering Alerts](#5-filtering-alerts)
6. [Agents View](#6-agents-view)
7. [Custom Dashboards](#7-custom-dashboards)
8. [Saved Searches](#8-saved-searches)
9. [Exporting Alert Data](#9-exporting-alert-data)

---

## 1. Accessing the Dashboard

Open `https://localhost:5601` in your browser. The dashboard uses a self-signed TLS certificate — accept the browser security warning to proceed.

**Login credentials:**

| Field | Value |
|-------|-------|
| Username | `admin` |
| Password | Set during first-login setup (see [integration guide](./README.md#4-dashboard-access)) |

After login you land on the **Wazuh** home page. If you see only the OpenSearch Dashboards interface without the Wazuh plugin, navigate to the top-left hamburger menu → **Wazuh**.

---

## 2. Home — Overview Panel

The Wazuh home page shows a real-time summary of the monitored environment:

| Widget | What it shows |
|--------|--------------|
| **Total alerts** | Alert count for the selected time window (default: last 24 hours) |
| **Alert evolution** | Timeline bar chart — spikes indicate unusual activity |
| **Alert severity distribution** | Pie chart of Low / Medium / High / Critical alerts |
| **Top agents** | Which containers generated the most events |
| **Top rules** | Most frequently triggered rules |
| **Security events map** | Geographic source IPs (for externally-sourced events) |

**Adjusting the time window:** Click the calendar icon in the top-right corner. Common selections:

- Last 1 hour — active incident investigation
- Last 24 hours — daily review
- Last 7 days — weekly audit
- Custom range — for forensic retrospective analysis

---

## 3. Viewing Active Alerts

### Security Events feed

Navigate to **Wazuh → Security Events**. This is the primary alert feed.

The table shows one row per alert with columns:

| Column | Description |
|--------|-------------|
| **Time** | Alert timestamp |
| **Agent** | Container that generated the event (e.g., `fastapi`, `worker-2`) |
| **Rule ID** | Numeric rule identifier (100001–100005 for custom OSINT rules) |
| **Rule description** | Human-readable alert text |
| **Level** | Wazuh severity level (1–15) |
| **Groups** | Compliance and classification tags |

Click any column header to sort. The feed auto-refreshes every 30 seconds by default.

### Filtering to custom OSINT rules only

To isolate the 5 custom OSINT rules from built-in Wazuh alerts:

1. In the search bar at the top of the Security Events page, type:
   ```
   rule.id: (100001 OR 100002 OR 100003 OR 100004 OR 100005)
   ```
2. Press Enter. The table now shows only OSINT-specific alerts.

### Alert severity badge colors

| Color | Level range | Severity |
|-------|-------------|----------|
| Blue | 1–6 | Low |
| Yellow | 7–9 | Medium |
| Orange | 10–12 | High |
| Red | 13–15 | Critical |

---

## 4. Alert Detail View

Click any alert row to open the detail panel on the right side (or click the expand icon for a full-page view).

The detail view shows:

### Summary tab

- **Rule** — ID, description, level, groups, MITRE ATT&CK mapping
- **Agent** — Name, OS, IP address, registration date
- **Manager** — Manager host that processed the alert
- **Timestamp** — Full ISO 8601 timestamp

### JSON tab

The raw decoded event as JSON. This is the most useful view for rule debugging and forensic analysis. Key fields for OSINT custom rules:

```json
{
  "timestamp": "2026-04-22T14:30:00.000Z",
  "rule": {
    "id": "100001",
    "description": "OSINT: 5+ failed authentication attempts in 10 minutes from same IP",
    "level": 10,
    "groups": ["authentication_failures", "pci_dss_10.2.4"]
  },
  "agent": {
    "id": "001",
    "name": "fastapi",
    "ip": "172.20.0.10"
  },
  "data": {
    "srcip": "192.168.1.42",
    "user": "investigator@pcdf.gov.br"
  }
}
```

### Visualization tab

Timeline of related events from the same agent within the surrounding time window. Useful for understanding the sequence of events leading to an alert.

---

## 5. Filtering Alerts

### Filter by agent

To see alerts from a specific container (e.g., only `worker-2` events):

**Method 1 — Search bar:**
```
agent.name: worker-2
```

**Method 2 — Click to filter:**  
In the alert table, click the agent name in any row. A filter pill appears at the top of the page.

### Filter by rule severity (level)

To see only High and Critical alerts (levels 10–15):
```
rule.level >= 10
```

To see Critical alerts only (levels 13–15):
```
rule.level >= 13
```

### Filter by rule group / compliance tag

To see all LGPD-related alerts:
```
rule.groups: lgpd_audit
```

To see all evidence integrity alerts:
```
rule.groups: evidence_integrity
```

### Filter by source IP

Useful when investigating a brute-force alert to track all activity from the same IP:
```
data.srcip: 192.168.1.42
```

### Combining filters

Filters combine with AND by default. Use the Kibana Query Language (KQL) syntax for complex queries:

```
rule.level >= 10 AND agent.name: fastapi AND NOT rule.id: 5763
```

### Removing filters

Click the **×** on any filter pill at the top of the page, or click **Clear all filters** to reset.

---

## 6. Agents View

Navigate to **Wazuh → Agents** to see the health and status of all enrolled containers.

### Agent status indicators

| Status | Meaning |
|--------|---------|
| **Active** (green) | Agent is connected and sending heartbeats |
| **Disconnected** (grey) | Agent has not sent a heartbeat in the configured timeout window |
| **Never connected** (red) | Agent enrolled but never sent any event |
| **Pending** (yellow) | Agent enrollment received but not yet acknowledged |

### Agent detail page

Click an agent name to open its dedicated page. From here you can:

- **Security Events** — all alerts from this specific agent
- **Integrity Monitoring** — file change events from the `syscheck` module (relevant for `/mnt/evidence`)
- **Vulnerabilities** — CVEs detected on the host OS packages
- **Configuration** — current `ossec.conf` as parsed by the manager

### Expected agents

| Agent name | Container | Required status |
|------------|-----------|----------------|
| `fastapi` | FastAPI application | Active |
| `worker-1` | Celery worker W1 | Active |
| `worker-2` | Celery worker W2 | Active |
| `worker-3` | Celery worker W3 | Active |
| `worker-4` | Celery worker W4 | Active |

If any required agent shows as **Disconnected**, check the [troubleshooting section](./README.md#7-troubleshooting) of the integration guide.

---

## 7. Custom Dashboards

Wazuh provides pre-built dashboards for common categories. You can also build custom dashboards for the OSINT use case.

### Accessing pre-built dashboards

Navigate to **OpenSearch Dashboards → Dashboard** (hamburger menu → Dashboard).

Pre-built Wazuh dashboards include:
- **Security Events** — general alert overview
- **FIM (File Integrity Monitoring)** — file change tracking
- **MITRE ATT&CK** — alerts mapped to ATT&CK techniques
- **PCI DSS / GDPR** — compliance-focused views

### Creating a custom OSINT Operations Dashboard

1. Go to **OpenSearch Dashboards → Dashboard → Create dashboard**
2. Click **Add** to add visualizations
3. Click **Create new visualization**

Recommended panels for an OSINT operations view:

| Panel type | Query | Purpose |
|------------|-------|---------|
| Metric | `rule.id: (100001 OR 100002 OR 100003 OR 100004 OR 100005)` count | Total OSINT alerts today |
| Bar chart | Group by `rule.id`, count | Alert distribution by rule |
| Data table | Top 10 `data.srcip` for rule 100001 | Brute-force source IPs |
| Timeline | `rule.level >= 10` count over time | High/Critical alert trend |
| Metric | `rule.id: (100003 OR 100004)` count last 1h | Critical alerts — last hour |

4. Click **Save** and name the dashboard `OSINT Operations`
5. Set it as the default landing page: **Management → Advanced Settings → defaultRoute**

---

## 8. Saved Searches

Save frequently-used queries to avoid retyping them during incident investigation.

### Creating a saved search

1. Navigate to **Wazuh → Security Events**
2. Enter your query in the search bar (e.g., `rule.level >= 13`)
3. Apply any column filters or time window settings
4. Click the **Save** icon (floppy disk) in the top bar
5. Name it descriptively: `Critical alerts - last 24h`

### Recommended saved searches for OSINT

| Name | Query | Use case |
|------|-------|----------|
| `OSINT rules — all` | `rule.id: (100001 OR 100002 OR 100003 OR 100004 OR 100005)` | Daily review |
| `Brute force attempts` | `rule.id: 100001` | Security monitoring |
| `Missing inquiry — today` | `rule.id: 100002` | Compliance audit |
| `Critical — last hour` | `rule.level >= 13 AND @timestamp >= now-1h` | Active incident |
| `Evidence tampering` | `rule.id: 100004` | Forensic review |

---

## 9. Exporting Alert Data

### Export from the Security Events table

1. Apply filters to isolate the alerts you need
2. Click the **Export** button (top-right of the table) → **CSV**
3. The file downloads as `wazuh-alerts-<timestamp>.csv`

### Export via OpenSearch API (for automated reporting)

```bash
# Export last 24h of High/Critical alerts as JSON
curl -sk -u admin:<password> \
  "https://localhost:9200/wazuh-alerts-*/_search" \
  -H "Content-Type: application/json" \
  -d '{
    "query": {
      "bool": {
        "filter": [
          { "range": { "rule.level": { "gte": 10 } } },
          { "range": { "@timestamp": { "gte": "now-24h" } } }
        ]
      }
    },
    "size": 1000,
    "sort": [{ "@timestamp": "desc" }]
  }' | python3 -m json.tool > osint-alerts-export.json
```

### Generating PDF reports (built-in)

The Wazuh dashboard includes a report generator for compliance purposes:

1. Open any pre-built or custom dashboard
2. Click **Reporting** in the top-right menu → **Generate PDF**
3. The PDF is saved to **Wazuh → Management → Reporting** for download

PDF reports include a timestamp and the current filter state, making them suitable for chain-of-custody documentation (CPP Art. 158-B).
