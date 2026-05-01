# Incident Response Procedures

**Project:** Buscador OSINT Automatizado (PCDF / UnB)
**Standard:** LGPD Art. 48 / CPP Art. 158-B
**Last updated:** 2026-05-01

---

## Table of Contents

1. [Severity Classification](#1-severity-classification)
2. [Notification Flow](#2-notification-flow)
3. [Response Procedures by Alert Type](#3-response-procedures-by-alert-type)
   - [Failed Login — Brute Force (Rule 100001)](#failed-login--brute-force-rule-100001)
   - [Search Without Inquiry (Rule 100002)](#search-without-inquiry-rule-100002)
   - [Unauthorized Network Access (Rule 100003)](#unauthorized-network-access-rule-100003)
   - [Evidence Tampering (Rule 100004)](#evidence-tampering-rule-100004)
   - [Account Lockout (Rule 100005)](#account-lockout-rule-100005)
4. [LGPD Art. 48 — Data Breach Notification Requirements](#4-lgpd-art-48--data-breach-notification-requirements)
5. [Post-Incident Procedures](#5-post-incident-procedures)
6. [Contact Directory](#6-contact-directory)

---

## 1. Severity Classification

Wazuh uses a numeric severity level (1–15). The following table maps Wazuh levels to operational severity tiers, SLA commitments, and responsible parties for this project.

| Wazuh Level | Tier | Color | SLA | First Responder |
|-------------|------|-------|-----|-----------------|
| 1–6 | **Low** | Blue | Review within 5 business days | Development team |
| 7–9 | **Medium** | Yellow | Review within 24 hours | Tech lead |
| 10–12 | **High** | Orange | Active response within 4 hours | Tech lead + DevOps |
| 13–15 | **Critical** | Red | Immediate response (< 30 minutes) | All team + PCDF CISO |

### Custom OSINT rules by severity tier

| Rule | Description | Level | Tier |
|------|-------------|-------|------|
| 100001 | Brute-force login | 10 | High |
| 100002 | Search without inquiry | 7 | Medium |
| 100003 | Unauthorized network access by worker | 14 | Critical |
| 100004 | Evidence tampering in MinIO | 14 | Critical |
| 100005 | Account-lockout transition | 12 | High |

---

## 2. Notification Flow

```
Wazuh Alert fires
    │
    ├─► Level ≥ 10 (High / Critical)
    │       ├─► Email → security-team@pcdf.gov.br (tech lead + CISO)
    │       └─► Webhook → Slack / Teams alert channel
    │
    └─► Level ≥ 13 (Critical only)
            └─► PagerDuty / on-call rotation (if configured)
                    │
                    ▼
            On-call engineer acknowledges alert (< 30 min)
                    │
                    ├─► Incident assessment: Is personal data involved?
                    │
                    ├─► YES — potential data breach
                    │       └─► Activate LGPD Art. 48 procedure (Section 4)
                    │
                    └─► NO — security incident without data breach
                            └─► Follow relevant response playbook (Section 3)
                                    └─► Create incident ticket
                                            └─► Post-incident review (Section 5)
```

### Wazuh integration configuration (add to manager `ossec.conf`)

**Email — High and Critical alerts:**
```xml
<integration>
  <name>email</name>
  <hook_url>smtp://mail.example.com</hook_url>
  <alert_format>json</alert_format>
  <level>10</level>
  <email_to>security-team@pcdf.gov.br</email_to>
</integration>
```

**Webhook — High and Critical alerts:**
```xml
<integration>
  <name>slack</name>
  <hook_url>${SLACK_WEBHOOK_URL}</hook_url>
  <alert_format>json</alert_format>
  <level>10</level>
</integration>
```

---

## 3. Response Procedures by Alert Type

---

### Failed Login — Brute Force (Rule 100001)

**Severity:** High (level 10)  
**Alert description:** 5+ failed authentication attempts from the same source IP within 10 minutes

#### Immediate actions (within 4 hours)

1. **Identify the source IP** from the alert's `data.srcip` field in the dashboard.

2. **Check concurrent sessions** — verify whether any authenticated session exists from that IP at the time of the alert:
   ```bash
   # Query active sessions from the FastAPI application logs
   docker exec fastapi grep "auth_success" /var/log/osint/app.log | \
     grep "192.168.1.42"  # replace with actual source IP
   ```

3. **Block the source IP** at the Nginx reverse proxy level:
   ```nginx
   # Add to nginx.conf deny list — requires container restart or reload
   deny 192.168.1.42;
   ```
   Then reload Nginx to apply the updated configuration:
   ```bash
   docker exec nginx nginx -s reload
   ```

4. **Lock the targeted account** — if a specific user account was targeted, disable it immediately via the admin API or database:
   ```bash
   # Example — mark user as locked in PostgreSQL
   docker exec postgres psql -U osint_user -d osint_db \
     -c "UPDATE users SET locked = true WHERE email = 'targeted@pcdf.gov.br';"
   ```

5. **Notify the targeted user** (if identifiable) and the PCDF security administrator.

#### Investigation

- Check if the brute-force attempt succeeded by looking for a `auth_success` event from the same IP after the alert timestamp.
- Review the pattern: is this a credential-stuffing attack (many users, same IP) or a targeted attack (one user, same IP)?
- Correlate with recent user activity reports to identify any compromised accounts.

#### Resolution criteria

- Source IP blocked at network boundary
- No successful authentication from that IP after the block
- Affected accounts reviewed and re-secured if compromised
- Incident documented with alert ID and remediation steps

---

### Search Without Inquiry (Rule 100002)

**Severity:** Medium (level 7)  
**Alert description:** A search was performed via the API without a valid `inquiry_id` field

#### Immediate actions (within 24 hours)

1. **Identify the user** from `data.user` in the alert detail.

2. **Review the search content** — retrieve the full log entry from the application log to see what data was queried:
   ```bash
   docker exec fastapi grep '"event":"search_request"' /var/log/osint/app.log | \
     grep '"inquiry_id":""'
   ```

3. **Assess whether this is a deliberate bypass or a client bug:**
   - If the same user has a history of properly-referenced searches, it may be a frontend bug or API misuse.
   - If the user has no history of valid inquiry IDs or is accessing via a non-standard client, treat as a deliberate bypass.

4. **Contact the user** to determine whether this was intentional. If the user is uncontactable or the search was clearly unauthorized, escalate to the PCDF administrator.

5. **Flag the search result** as unvalidated in the audit log — the dossier must not be delivered to the requester until the inquiry number is confirmed.

#### Investigation

- Pull all searches by this user for the last 30 days and identify any pattern of missing inquiry IDs.
- If this is systemic (multiple users, same time window), it may indicate a frontend deployment that omits the field — check recent application deployments.

#### Resolution criteria

- User contacted and missing inquiry ID resolved or access suspended
- The specific search dossier flagged in the audit log until resolved
- Root cause identified: bug vs. deliberate bypass
- Incident documented

---

### Unauthorized Network Access (Rule 100003)

**Severity:** Critical (level 14)  
**Alert description:** A Celery worker container attempted a TCP connection to PCDF internal network ranges (`10.0.0.0/8` or `172.16.0.0/12`)

#### Immediate actions (within 30 minutes)

1. **Acknowledge the alert** in the Wazuh dashboard and Slack channel.

2. **Identify the specific container** from `data.container_id` in the alert:
   ```bash
   # Inspect the container's network connections at the moment of detection
   docker inspect worker-2 --format '{{.NetworkSettings.Networks}}'
   ```

3. **Isolate the container immediately** — disconnect it from the shared network without stopping it (to preserve in-memory forensic state):
   ```bash
   # Disconnect from osint-net (stops all outbound traffic)
   docker network disconnect osint-net worker-2

   # DO NOT stop or rm the container — preserve state for forensic analysis
   ```

4. **Pause the container** to freeze its state while preserving memory:
   ```bash
   docker pause worker-2
   ```

5. **Notify PCDF CISO immediately** — this event represents a potential lateral movement attempt against internal PCDF infrastructure.

6. **Capture forensic artifacts** before any further action:
   ```bash
   # Export container filesystem snapshot
   docker export worker-2 > forensic-worker-2-$(date +%Y%m%d-%H%M%S).tar

   # Export container logs
   docker logs worker-2 > forensic-worker-2-logs-$(date +%Y%m%d-%H%M%S).txt

   # Hash all artifacts (CPP Art. 158-B)
   sha256sum forensic-worker-2-*.tar forensic-worker-2-*.txt > forensic-checksums.sha256
   ```

7. **Redirect Celery tasks** from the isolated worker to the remaining healthy workers to maintain operational continuity.

#### Investigation

- Determine what task the worker was executing at the time of the event — check the Celery task queue and result backend.
- Review the worker container's recent log entries for signs of command injection or a compromised scraping target.
- Identify the destination IP — is it a known PCDF system? This determines the blast radius.
- Check if other workers show similar behavior (coordinated compromise vs. isolated).

#### Assess for data breach

- Was any data successfully transmitted to the destination IP before isolation?
- If yes → activate the LGPD Art. 48 data breach procedure (Section 4).

#### Resolution criteria

- Container isolated and paused
- Forensic artifacts captured and hashed
- PCDF CISO notified
- Root cause identified
- Clean replacement container deployed from the original image
- Network access controls reviewed and tightened

---

### Evidence Tampering (Rule 100004)

**Severity:** Critical (level 14)  
**Alert description:** Unauthorized `PUT` or `DELETE` operation on the MinIO evidence bucket

#### Immediate actions (within 30 minutes)

1. **Acknowledge the alert** immediately.

2. **Activate automatic quarantine** — Wazuh's active response should have already triggered the quarantine script. Verify:
   ```bash
   # Check if quarantine was applied to the affected object
   docker exec minio mc stat osint/evidence/<object_key>
   # Look for: retention mode COMPLIANCE and tag quarantine=true
   ```

3. **If automatic quarantine failed**, apply it manually:
   ```bash
   # Apply WORM lock — prevents further modification or deletion
   docker exec minio mc retention set --recursive COMPLIANCE "720h" \
     osint/evidence/<object_key>

   # Tag the object for forensic review
   docker exec minio mc tag set osint/evidence/<object_key> \
     "quarantine=true&alert_id=<wazuh_alert_id>&timestamp=$(date -u +%Y%m%dT%H%M%SZ)"
   ```

4. **Identify the actor** from `data.source_ip` and `data.user` in the alert. Revoke their MinIO access credentials immediately:
   ```bash
   docker exec minio mc admin user disable osint <username>
   ```

5. **Escalate immediately** to:
   - PCDF CISO
   - Project tech lead
   - The originating investigator for the affected case (if identifiable)

6. **Preserve all audit evidence** — do not restart MinIO or the manager container until forensic artifacts are captured.

#### Forensic analysis

- Retrieve the complete MinIO audit log for the 24-hour window surrounding the alert.
- Verify the SHA-256 hash of the affected evidence object against the originally-stored hash in PostgreSQL:
  ```bash
  # Compute current hash of the object
  docker exec minio mc cat osint/evidence/<object_key> | sha256sum

  # Compare against the stored hash
  docker exec postgres psql -U osint_user -d osint_db \
    -c "SELECT sha256_hash FROM evidence_registry WHERE object_key = '<object_key>';"
  ```
- If the hashes do not match, the evidence has been tampered with — this is a **confirmed evidence integrity failure** with legal consequences under CPP Art. 158-B.

#### Assess for data breach

- Tampering with evidence may expose personal data (CPF, RG, addresses) stored in evidence objects.
- If personal data was accessed or exfiltrated → activate the LGPD Art. 48 data breach procedure (Section 4).

#### Resolution criteria

- Affected object quarantined with WORM lock applied
- Actor's credentials revoked
- SHA-256 integrity verification completed
- PCDF CISO and case investigator notified
- Forensic artifacts captured, hashed, and stored securely
- Incident report filed (see Section 5)
- Chain-of-custody log entry created (CPP Art. 158-B)

---

### Account Lockout (Rule 100005)

**Severity:** High (level 12)
**Alert description:** A user account just transitioned to "locked" because it crossed `AUTH_FAILED_LOGIN_THRESHOLD` (default: 5 failed logins) and is now locked for `AUTH_LOCKOUT_MINUTES` (default: 15 minutes)

> **Note:** Where rule 100001 fires from the **source-IP angle** (5+ failures from one IP across any users), 100005 fires from the **user-account angle** (one user crossed the threshold, regardless of IP distribution). Both can fire on the same incident; treat them as complementary signals.

#### Immediate actions (within 4 hours)

1. **Identify the affected user** from `data.email` and `data.user_id` in the alert. Cross-reference with PCDF directory to confirm whether this is a real investigator account or a synthetic/test account.

2. **Check for a successful login afterward** — if the attacker had the correct password and was locked out by rate-limiting, the auth service rejects them with HTTP 423 even with valid credentials until the lockout expires. Look for a successful `auth_success` event from any IP **after** `data.locked_until`:
   ```bash
   docker exec backend grep '"event":"login_success"' /var/log/osint/app.log | \
     grep '"user_id":42'  # replace with actual user_id from the alert
   ```

3. **Review the source IP distribution** of the failures by querying the `audit_logs` table:
   ```sql
   SELECT payload->>'ip' AS ip, count(*)
   FROM audit_logs
   WHERE action = 'login_failed'
     AND entity_type = 'User'
     AND entity_id = '<user_id>'
     AND created_at >= now() - interval '30 minutes'
   GROUP BY 1
   ORDER BY 2 DESC;
   ```
   - If failures cluster on **one IP** → likely a single attacker; correlate with rule 100001.
   - If failures are spread across **many IPs** → distributed attack (credential stuffing); rule 100001 will not fire, and 100005 is the only signal.

4. **Notify the affected user** out-of-band (phone / Teams / Slack — not email if the account is suspected compromised) so they can reset their password as soon as the lockout expires.

5. **Force a password reset** via the admin API if there is any indication the password was guessed (e.g., a prior `auth_success` from an unfamiliar IP):
   ```http
   POST /api/auth/admin/reset-password
   { "target_user_id": 42, "new_password": "...", "admin_password_confirmation": "..." }
   ```

#### Investigation

- **Pattern check** — pull the user's full failed-login history for the last 30 days to detect a recurring brute-force pattern against the same account.
- **Cross-rule correlation** — search the dashboard for any 100001 alert in the same 10-minute window targeting the same `data.email`. If both fired, the attacker is a single IP source against a single user (highest-confidence signal).
- **No re-fire on subsequent attempts** — by design, 100005 fires **once** per lockout transition, not on every login attempt against an already-locked account. If you see multiple 100005 events for the same user within `AUTH_LOCKOUT_MINUTES`, the lockout was released and re-triggered, which usually means an attacker is grinding past the rate limit; treat as escalation.

#### Resolution criteria

- Source IPs reviewed; blocked at Nginx if appropriate (see rule 100001 procedure)
- User contacted out-of-band; password reset if compromise suspected
- No `auth_success` from unfamiliar IPs after the lockout expires
- Incident documented in the audit log; if any successful login from an attacker is confirmed, escalate to LGPD Art. 48 (Section 4)

---

## 4. LGPD Art. 48 — Data Breach Notification Requirements

> **Legal basis:** Lei 13.709/2018 (LGPD), Art. 48: *"O controlador deverá comunicar à autoridade nacional e ao titular a ocorrência de incidente de segurança que possa acarretar risco ou dano relevante aos titulares."*

A LGPD Art. 48 notification is required when a confirmed security incident may result in **relevant risk or damage to data subjects** — meaning incidents involving unauthorized access to, modification of, or exfiltration of personal data held by the PCDF OSINT system.

### Triggers that require notification

| Incident | Notification required? |
|----------|----------------------|
| Brute-force attempt with no successful login | No |
| Brute-force attempt with confirmed successful login + data access | **Yes** |
| Search without inquiry — API bug, no data exfiltration | No |
| Search without inquiry — deliberate unauthorized search of personal data | **Yes** |
| Worker network access — no data transmission confirmed | No |
| Worker network access — data transmission to external host confirmed | **Yes** |
| Evidence tampering — integrity check passed (no data modified) | No |
| Evidence tampering — integrity check failed (data modified or deleted) | **Yes** |

### Notification procedure

#### Step 1 — Document the incident (immediately on confirmation)

Prepare an incident report containing:
- Date and time of discovery
- Date and time the breach is believed to have started
- Categories and approximate number of personal data records affected
- Types of personal data involved (name, CPF, address, image, etc.)
- Likely consequences for data subjects
- Measures already taken or planned

#### Step 2 — Notify ANPD (within 72 hours of confirmation)

The ANPD (Autoridade Nacional de Proteção de Dados) must be notified within **72 hours** of the breach being confirmed. Late notification requires a justification for the delay.

**Notification channel:** https://www.gov.br/anpd/  
**Format:** ANPD's official incident notification form

Required fields in the ANPD notification:
- [ ] Identity and contact details of the data controller (PCDF)
- [ ] Name and contact details of the DPO (Encarregado)
- [ ] Description of the nature of the breach (categories and number of records)
- [ ] Names and contact details of the Data Protection Officer if applicable
- [ ] Description of likely consequences
- [ ] Description of measures taken or proposed to address the breach
- [ ] Reason for any delay if notification is after 72 hours

#### Step 3 — Notify affected data subjects (within reasonable time)

After notifying the ANPD, notify the individuals whose personal data was involved. The notification must be clear and use plain language. It must include:
- [ ] Nature of the incident
- [ ] Personal data categories affected
- [ ] Measures recommended for self-protection
- [ ] Contact for data subjects to ask questions (DPO contact)

#### Step 4 — LGPD compliance checklist

- [ ] Incident identified and breach confirmed
- [ ] Scope of affected personal data documented (categories + estimated count)
- [ ] ANPD notified within 72 hours of confirmation
- [ ] Affected data subjects notified with complete information
- [ ] Incident report filed in the audit log with SHA-256 hash of all evidence artifacts
- [ ] All notification timestamps recorded
- [ ] Post-incident review scheduled within 30 days (Section 5)

---

## 5. Post-Incident Procedures

### Incident report

Create an incident report in the project's issue tracker (GitHub) with the label `incident` within 24 hours of resolution. The report must include:

| Field | Required content |
|-------|-----------------|
| **Alert ID** | Wazuh alert ID from the dashboard |
| **Rule triggered** | Rule ID and description |
| **Detection time** | Timestamp of the Wazuh alert |
| **Response time** | Timestamp of first human acknowledgment |
| **Resolution time** | Timestamp of confirmed containment |
| **Root cause** | Technical explanation of how the incident occurred |
| **Impact assessment** | Systems affected, data involved, operational impact |
| **Remediation steps** | Exact actions taken to contain and resolve |
| **Preventive measures** | Changes to rules, code, or procedures to prevent recurrence |
| **LGPD notification** | Whether ANPD notification was required and timestamp if filed |

### Forensic audit requirement (CPP Art. 158-B)

Per section 6.2.6 of `documentation/analysis/Projeto_02_Buscador_OSINT_Analise.md` (*Prontidão forense*): the OSINT tool itself must be auditable if compromised. All incident artifacts must be:

- Hashed with SHA-256 at time of capture
- Stored in a location outside the affected container (not MinIO evidence bucket)
- Referenced in the incident report with their hashes
- Retained for a minimum of 5 years (PCDF records policy)

### Post-incident review

Schedule a 30-minute team review within 30 days of incident resolution. Agenda:
1. Walk through the incident timeline
2. Identify detection gaps (was the alert timely? complete?)
3. Identify response gaps (were the procedures sufficient?)
4. Update rules, procedures, or code as needed
5. Document the review outcomes in the incident ticket

---

## 6. Contact Directory

| Role | Responsibility | Contact |
|------|---------------|---------|
| Tech Lead | First responder for High alerts; escalates Critical | See project README |
| PCDF CISO | Notified for all Critical alerts; owns LGPD notifications | PCDF internal directory |
| ANPD | Regulatory authority — data breach notification recipient | https://www.gov.br/anpd/ |
| On-call engineer | 24/7 response for Critical alerts (if rotation configured) | See team schedule |

> Keep this contact directory updated. Outdated contacts are a common failure mode during incident response.
