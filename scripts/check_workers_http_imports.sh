#!/usr/bin/env bash
set -euo pipefail

# workers/shared/proxy_client.py is the sanctioned outbound HTTP client.
# Scrapers should depend on ProxyClient instead of importing HTTP clients directly.
offenders=$(
  grep -rEn --include='*.py' \
    '^[[:space:]]*(import[[:space:]]+(requests|httpx|urllib3|urllib\.request)\b|from[[:space:]]+(requests|httpx|urllib3|urllib\.request)\b|from[[:space:]]+urllib[[:space:]]+import[[:space:]]+request\b)' \
    workers/scrapers/ || true
)

if [ -n "$offenders" ]; then
  echo "workers/scrapers/ must use ProxyClient only; direct HTTP imports are forbidden:"
  echo "$offenders" | sed 's/^/  - /'
  exit 1
fi
