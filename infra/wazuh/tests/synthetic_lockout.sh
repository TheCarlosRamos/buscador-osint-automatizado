#!/usr/bin/env bash
# infra/wazuh/tests/synthetic_lockout.sh — issue #30 acceptance test
#
# End-to-end check that a synthetic brute-force run against the FastAPI auth
# endpoint produces a Wazuh alert (rule 100005 — account-lockout transition)
# in the indexer within 60 seconds.
#
# Pre-conditions:
#   - `docker compose --profile siem up -d` has been run.
#   - `docker compose up -d backend` has been run with SIEM_TRANSPORT != noop.
#   - infra/wazuh/SETUP.md has been completed (certs, passwords).
#   - A seedable user exists at the email below; defaults match the dev
#     bootstrap admin from migration 0003_seed_bootstrap_admin.

set -euo pipefail

API_URL="${API_URL:-http://localhost:8000}"
INDEXER_URL="${INDEXER_URL:-https://localhost:9200}"
INDEXER_USER="${INDEXER_USER:-admin}"
INDEXER_PASS="${WAZUH_INDEXER_PASSWORD:-SecretPassword}"
TEST_EMAIL="${TEST_EMAIL:-admin@pcdf.example.com}"
WRONG_PASSWORD="${WRONG_PASSWORD:-WRONG-on-purpose-$$}"
ATTEMPTS="${ATTEMPTS:-5}"
DEADLINE_SECONDS="${DEADLINE_SECONDS:-60}"

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%SZ)" "$*"; }

log "synthetic lockout test — target=${API_URL} indexer=${INDEXER_URL} email=${TEST_EMAIL}"

# 1) Burst N+1 wrong-password attempts. The Nth crosses the lockout threshold.
log "sending ${ATTEMPTS} failed-login attempts"
for i in $(seq 1 "${ATTEMPTS}"); do
    code="$(curl -s -o /dev/null -w '%{http_code}' \
        -H 'Content-Type: application/json' \
        -X POST "${API_URL}/api/auth/login" \
        -d "{\"email\":\"${TEST_EMAIL}\",\"password\":\"${WRONG_PASSWORD}\"}")"
    log "  attempt ${i}/${ATTEMPTS}: HTTP ${code}"
done

# 2) Poll the Wazuh indexer for rule.id=100005 matching the test user. The
#    agent forwards within ~10 s; we give it up to 60 s of slack.
log "polling indexer for rule.id=100005 (deadline=${DEADLINE_SECONDS}s)"
deadline=$(( $(date +%s) + DEADLINE_SECONDS ))
query=$(cat <<EOF
{
  "size": 1,
  "query": {
    "bool": {
      "must": [
        { "term":  { "rule.id": "100005" } },
        { "match": { "data.email": "${TEST_EMAIL}" } },
        { "range": { "@timestamp": { "gte": "now-5m" } } }
      ]
    }
  }
}
EOF
)

while [ "$(date +%s)" -lt "${deadline}" ]; do
    hits="$(curl -sk -u "${INDEXER_USER}:${INDEXER_PASS}" \
        -H 'Content-Type: application/json' \
        -X POST "${INDEXER_URL}/wazuh-alerts-*/_search" \
        -d "${query}" | sed -n 's/.*"total":{"value":\([0-9]*\).*/\1/p' | head -1 || echo 0)"
    if [ -n "${hits}" ] && [ "${hits}" -gt 0 ]; then
        log "PASS — ${hits} alert(s) for rule 100005 found"
        exit 0
    fi
    sleep 3
done

log "FAIL — no alert for rule 100005 surfaced within ${DEADLINE_SECONDS}s"
log "       tail manager logs: docker compose logs --tail=100 wazuh.manager"
exit 1
