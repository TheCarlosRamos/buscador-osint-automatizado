# Anonymity verification — automated egress-IP test

Issue **#24** acceptance requires proving that worker outbound traffic does
not leak the PCDF institutional IP. The manual operator check:

```bash
docker compose exec workers curl https://api.ipify.org
```

is replaced in CI and local integration runs by
``workers/tests/integration/test_anonymity.py``.

## What the test does

1. Builds a real :class:`~workers.shared.proxy_pool.ProxyPool` from
   ``PROXY_POOL_URLS`` (comma-separated HTTP proxy URLs).
2. Issues ``ProxyClient.get('https://api.ipify.org')`` with
   ``ANONYMITY_REQUIRED`` behaviour enabled (fail-closed if the pool would
   issue a direct request).
3. Parses the returned IPv4 address and asserts it is **not** contained in
   any CIDR from ``PCDF_CIDR_BLOCKS``.

On failure the assertion names the **offending CIDR** (for example
``10.0.0.0/8``), so operators can tell whether the leak matches the
institutional range they configured.

## Environment variables

| Variable | Required | Default | Purpose |
|----------|----------|---------|---------|
| `PROXY_POOL_URLS` | Yes (for this test) | — | Comma-separated HTTP proxy URLs, same as production workers. |
| `PCDF_CIDR_BLOCKS` | No | `10.0.0.0/8,172.16.0.0/12` | Comma-separated CIDRs that must **not** appear as egress IPs. |
| `ANONYMITY_REQUIRED` | No | read by `ProxyClient` | Set `true` in production; the test always passes `anonymity_required=True` explicitly. |
| `SCRAPE_MIN_DELAY_MS` / `SCRAPE_MAX_DELAY_MS` | No | `0` in test conftest | Jitter disabled so the integration test stays fast. |

Deploy-specific ranges (for example a dedicated UnB egress net) can be
appended to ``PCDF_CIDR_BLOCKS`` without code changes.

## Run locally

### Option A — contracted or dev proxy

Point ``PROXY_POOL_URLS`` at any working HTTP proxy (proxy-cheap residential,
a team mitmproxy instance, etc.):

```bash
export PROXY_POOL_URLS='http://user:pass@host:port'
export PCDF_CIDR_BLOCKS='10.0.0.0/8,172.16.0.0/12'

cd workers
uv pip install --system -e ../shared ".[dev]"
python -m pytest tests/integration/test_anonymity.py -m integration -v
```

### Option B — local mitmproxy (no paid credentials)

```bash
docker run --rm -p 8080:8080 mitmproxy/mitmproxy:10.4.2 \
  mitmdump --mode regular --listen-host 0.0.0.0 --listen-port 8080

export PROXY_POOL_URLS='http://127.0.0.1:8080'
cd workers && python -m pytest tests/integration/test_anonymity.py -m integration -v
```

The test skips automatically when ``PROXY_POOL_URLS`` is unset so unit-only
runs stay frictionless.

## CI (push to `main`)

The ``workers-tests`` job in ``.github/workflows/ci-quality.yml`` starts a
**mitmproxy** service container (forward proxy on port 8080), sets
``PROXY_POOL_URLS=http://127.0.0.1:8080``, and runs the integration test with
``continue-on-error: false``. A regression that returns a PCDF-range IP breaks
the build.

CI does not use production proxy credentials; mitmproxy only proves the
``ProxyClient`` → proxy → internet path is wired. Production still relies on
``ANONYMITY_REQUIRED=true`` and a contracted residential exit (#198).

## Failure modes

| Symptom | Likely cause |
|---------|----------------|
| `Anonymity check failed: egress IP X is inside PCDF CIDR Y` | Proxy bypassed or empty pool with direct egress; fix pool config or enable fail-closed mode. |
| `AnonymityRequiredError` | Pool empty while anonymity is mandatory — expected prod-safe behaviour. |
| `ProxyExhaustedError` | All proxy hops failed (bad URL, network block, target down). |
| Test skipped: `PROXY_POOL_URLS is not set` | Local run without proxy — set env or use CI. |

## Related docs and code

- Proxy chain overview: [proxy-anonymity.md](./proxy-anonymity.md)
- ``ProxyClient``: ``workers/shared/proxy_client.py``
- CIDR helper: ``workers/shared/pcdf_cidr.py``
- Integration test: ``workers/tests/integration/test_anonymity.py``
