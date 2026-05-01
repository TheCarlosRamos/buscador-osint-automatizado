# SIEM Webhook Relay (`SIEM_TRANSPORT=webhook`)

**Project:** Buscador OSINT Automatizado (PCDF / UnB)
**Last updated:** 2026-05-01
**Issue:** #83

How the FastAPI auth service emits an out-of-band HTTP webhook on every account-lockout transition, when to use it, and what happens when the receiver is down.

For the broader story of how lockout-emit fits into the Wazuh ruleset, see [`custom-rules.md` Rule 100005](./custom-rules.md#rule-100005--account-lockout-transition).

---

## 1. Why two paths

The lockout emitter at [`backend/src/observability/wazuh.py`](../../backend/src/observability/wazuh.py) writes to **two** sinks, both fire-and-forget:

| Sink | Always on? | Picked up by |
|---|---|---|
| `structlog` JSON line on stdout / log file | **Yes** | The Wazuh agent on the FastAPI container (when `SIEM_TRANSPORT != noop`). Rule **100005** matches it. |
| `httpx`/`urllib`-style POST to `SIEM_WEBHOOK_URL` | Only when `SIEM_TRANSPORT=webhook` | Whatever endpoint you point at — Wazuh integration, Slack incoming webhook, a custom relay |

In a production deployment with the agent running, the structlog path is sufficient. The webhook is for:

1. **Defense in depth** — a second path ensures the alert lands even if the agent has been disabled or compromised.
2. **Environments without the agent** — staging or local dev where the full Wazuh stack isn't running, but you still want to see the event flow somewhere (e.g., a Discord webhook).
3. **Direct routing to incident-response tooling** — Slack / Teams / PagerDuty webhooks can consume the same JSON without going through Wazuh.

---

## 2. Configuration

| Env var | Default | Description |
|---|---|---|
| `SIEM_TRANSPORT` | `noop` | Set to `webhook` to enable the second sink |
| `SIEM_WEBHOOK_URL` | *(empty)* | HTTP(S) URL to POST to. Required when `SIEM_TRANSPORT=webhook`; empty value logs a warning and skips the POST without breaking auth |
| `SIEM_WEBHOOK_TIMEOUT_SECONDS` | `2.0` | Per-request timeout. The auth response (HTTP 423) is delayed by up to this duration when the webhook is slow |

All three are exported into the `backend` service in [`docker-compose.yml`](../../docker-compose.yml). Override in `.env`:

```env
SIEM_TRANSPORT=webhook
SIEM_WEBHOOK_URL=https://wazuh.example.com/integrations/osint
SIEM_WEBHOOK_TIMEOUT_SECONDS=2.0
```

> **Scheme check:** the emitter rejects any `SIEM_WEBHOOK_URL` whose scheme is not `http` or `https` (`file://`, `ftp://`, `javascript:` etc. log a warning and skip the POST). This sidesteps bandit's B310 warning by validating the scheme up front.

---

## 3. Payload

POST body — `application/json`, identical to the JSON written by `structlog`:

```json
{
  "event": "account_locked",
  "user_id": 42,
  "email": "investigator@pcdf.gov.br",
  "source_ip": "192.168.1.42",
  "user_agent": "Mozilla/5.0 ...",
  "failed_login_count": 5,
  "locked_until": "2026-05-01T12:30:00+00:00"
}
```

`source_ip` and `user_agent` may be `null` if the FastAPI server can't resolve them (e.g., behind some proxies without `X-Forwarded-For` configured).

---

## 4. Failure modes — auth flow never breaks

The emitter follows a **commit-then-emit** discipline: the durable `audit_logs` row is written and committed **before** `emit_account_lockout` is called. If the webhook is unreachable, slow, or returns 5xx, the auth flow continues without retry:

| Webhook returns | Emitter behavior | Auth flow |
|---|---|---|
| 2xx | Logs nothing; success path | HTTP 423 returned to user normally |
| 3xx / 4xx | Logs `siem_webhook_non_2xx` at WARN | HTTP 423 returned to user normally |
| 5xx | Logs `siem_webhook_non_2xx` at WARN | HTTP 423 returned to user normally |
| Connection refused / DNS error | Logs `siem_webhook_failed` at WARN | HTTP 423 returned to user normally |
| Read timeout (≥ `SIEM_WEBHOOK_TIMEOUT_SECONDS`) | Logs `siem_webhook_failed` at WARN | HTTP 423 returned to user, delayed by up to the timeout |
| Non-http(s) URL | Logs `siem_webhook_invalid_scheme` at WARN | HTTP 423 returned to user normally |

The audit row in `audit_logs` is the source of truth — the alert is the page. Wazuh can be down for hours and the lockout still applies and is still recoverable from the database.

---

## 5. Wire diagram

```
┌──────────────────────────────────────────────────────────────────────┐
│ backend/src/auth/service.py — login()                                │
│   ↓ db.commit()  (durable audit row written)                         │
│   if locked:                                                         │
│     emitter.emit_account_lockout(...)                                │
│       ├─► structlog.warning("account_locked", ...)                   │
│       │     ↓ stdout / /var/log/osint/app.log                        │
│       │     ↓ Wazuh agent (running iff SIEM_TRANSPORT != noop)       │
│       │     ↓ wazuh.manager UDP/1514                                 │
│       │     ↓ rule 100005 matches                                    │
│       │     ↓ wazuh.indexer (alerts index)                           │
│       │     ↓ wazuh.dashboard ← https://localhost:5601               │
│       │                                                              │
│       └─► (only when SIEM_TRANSPORT=webhook)                         │
│             httpx POST → SIEM_WEBHOOK_URL                            │
│             ↓ Wazuh integration / Slack / custom relay               │
│     raise AuthError("account_locked", 423)                           │
└──────────────────────────────────────────────────────────────────────┘
```

---

## 6. Verifying locally

### Without a Wazuh stack — just exercise the webhook

A free public echo service is enough to confirm the POST fires with the right body:

```bash
# In .env
SIEM_TRANSPORT=webhook
SIEM_WEBHOOK_URL=https://httpbin.org/post

docker compose up -d backend

# Trigger a lockout
for i in 1 2 3 4 5; do
  curl -sk -X POST http://localhost:8000/api/auth/login \
    -H 'Content-Type: application/json' \
    -d '{"email":"admin@pcdf.example.com","password":"WRONG"}'
done

# Inspect backend logs — you should see a structlog `account_locked` line
docker compose logs backend | grep account_locked
```

httpbin echoes the request body back; check the response in your local terminal or browser.

### With a real Wazuh stack — see [`agent-deployment.md` §4](./agent-deployment.md#4-verification) and the synthetic test:

```bash
./infra/wazuh/tests/synthetic_lockout.sh
```

---

## 7. Notes for production deployments

- **Don't point `SIEM_WEBHOOK_URL` at an internet-exposed endpoint without authentication** — the payload includes the user's email and source IP. Use a private network endpoint or a webhook with HMAC verification.
- **Slack incoming webhooks** accept a slightly different shape; if you want the lockout to land directly in Slack (without going through Wazuh), wrap the URL in a small relay that reformats the payload to Slack's blocks API. The emitter doesn't transform the body — the contract is "POST our JSON".
- **Wazuh integrations** can ingest this body if you write a small `integrations/osint-lockout.py` script in the manager container. See [Wazuh's integration guide](https://documentation.wazuh.com/current/user-manual/manager/integration-with-external-apis.html).
