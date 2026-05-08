# Proxy Anonymity — Residential Static IP (proxy-cheap)

This doc captures **how the proxy chain works today** (single static
residential IP via proxy-cheap, contracted under #198) so other teams can
plan around it without re-deriving the answer from the codebase.

> **TL;DR**
> - One static residential IP (proxy-cheap). Real credentials live in
>   `documentation/secops/proxy-credentials.local.md` (gitignored —
>   never commit).
> - Set `PROXY_POOL_URLS=http://<user>:<pass>@<host>:<port>` (single URL)
>   or `secret/osint/proxy_pool` in Vault. Restart workers.
> - Set `RESIDENTIAL_PROXY_ENABLED=true` to unlock Instagram, Facebook,
>   TikTok, and Google scrapers.
> - Per-request jitter delays (`SCRAPE_MIN_DELAY_MS=1500` /
>   `SCRAPE_MAX_DELAY_MS=4500`) protect the single exit IP from bans,
>   with extra multipliers on social-media targets.
> - Recommend `WORKER_CONCURRENCY=2` (down from 4) — parallel workers
>   sharing one exit IP compound ban risk.

## Migrated from Webshare free-tier

The first iteration (#23 / #24) shipped the proxy-pool plumbing
(`workers/shared/proxy_pool.py`, `ProxyClient`, UA rotation, auto-park,
recovery loop) without a contracted provider. The MVP filled that gap
with Webshare's 10 free-tier datacenter IPs — civic-data scrapers worked
through datacenter exits, but Instagram/Facebook/TikTok/Google were
filtered out (`requires_residential_proxy=True`) because social
platforms aggressively block datacenter ASNs.

This doc replaces the Webshare instructions. The pool plumbing is
unchanged: `ProxyPool` handles a one-entry pool the same as a 10-entry
one. The "round-robin" no longer rotates (only one IP), but UA rotation
and per-request jitter still do their job.

> **Existing dev creds:** `documentation/secops/proxy-credentials.local.md`
> is gitignored via the `*.local.md` pattern. Check
> `git check-ignore -v <file>` if you ever see it in `git status` —
> credentials must never be committed.

## Quick start (proxy-cheap)

1. Pull the credentials from the local doc (or your password manager).
   Format: `http://<user>:<pass>@<host>:<port>`.
2. Paste it into your `.env`:

   ```bash
   PROXY_POOL_URLS=http://<user>:<pass>@<host>:<port>
   RESIDENTIAL_PROXY_ENABLED=true
   ANONYMITY_REQUIRED=true
   ```

3. Restart workers: `docker compose up -d workers`. The boot log should
   show `proxy_pool_loaded count=1` and `scraper_plugins_discovered`
   listing 10 active plugins (Wikipedia, DOU, DODF, Jusbrasil, LinkedIn,
   Kwai, Google, Instagram, TikTok, Facebook).
4. (Operational hygiene) keep `ANONYMITY_REQUIRED=true` so a regression
   that empties the pool fails closed instead of silently leaking the
   host IP.

## Anti-ban delay

A single exit IP means every request shares the same fingerprint, so
back-to-back machine-speed requests are the obvious ban signal.
`ProxyClient._apply_request_delay` sleeps a random duration in the
baseline window `[SCRAPE_MIN_DELAY_MS, SCRAPE_MAX_DELAY_MS]` **before
every HTTP attempt — including retries** after a 403 or connection
error. Bans hit hardest after consecutive failures, so the delay must
apply on every rotation, not just the first call.

That baseline is then multiplied per target host. Default multipliers:

| Host match                | Factor |
|--------------------------|--------|
| `instagram.com`          | `2.0`  |
| `facebook.com`           | `2.0`  |
| `html.duckduckgo.com`    | `2.0`  |
| `tiktok.com`             | `2.0`  |
| `google.com`             | `1.5`  |
| everything else          | `1.0`  |

Host matching is suffix-aware, so `www.instagram.com` inherits the
`instagram.com` factor. Operators can override or extend the defaults
with `SCRAPE_DOMAIN_MULTIPLIERS` as a JSON object merged onto the
built-in map, for example:

```json
{"wikipedia.org": 0.5, "google.com": 2.0}
```

| Env var                | Default | Purpose                                      |
|------------------------|---------|----------------------------------------------|
| `SCRAPE_MIN_DELAY_MS`  | 1500    | Lower bound of the per-request jitter sleep. |
| `SCRAPE_MAX_DELAY_MS`  | 4500    | Upper bound. Set both to 0 to disable.       |
| `SCRAPE_DOMAIN_MULTIPLIERS` | empty | JSON override/extension for per-domain delay factors. |

Tests pass `min_delay_ms=0, max_delay_ms=0` via ctor kwargs to skip the
sleep entirely. Production should leave the defaults.

## Architecture

```
                    ┌────────────────────────┐
                    │ workers (scraper-net)  │
                    │   ProxyClient          │
                    │   ProxyPool (size=1)   │
                    └──────────┬─────────────┘
                               │ HTTP via PROXY_POOL_URLS
                               │ + UA rotation + jitter delay
                               ▼
                    ┌────────────────────────┐
                    │ proxy-cheap residential│
                    │ static exit IP         │
                    └──────────┬─────────────┘
                               │
                               ▼
                          target site
```

`ProxyPool.lease()` returns the single configured URL; `ProxyClient`
rotates User-Agent per request from the curated 50+ fingerprint pool and
sleeps a random `[1.5s, 4.5s]` baseline jitter before each attempt,
scaled up per domain for higher-risk targets. On 403 or connection error
the pool's failure counter ticks; after 5 consecutive failures the proxy
is parked, and the recovery beat task probes it back to life every 5
minutes.

## What works

| Scraper      | Status with residential static IP | Notes                                            |
|--------------|----------------------------------|--------------------------------------------------|
| `wikipedia`  | ✅ Works                          | MediaWiki API doesn't ASN-block.                 |
| `dou`        | ✅ Works                          | Brazilian gov't site.                            |
| `dodf`       | ✅ Works                          | Same as DOU.                                     |
| `jusbrasil`  | ✅ Works                          | Occasional CAPTCHAs; generally passes.           |
| `linkedin`   | ✅ Works                          | Public profile pages render.                     |
| `kwai`       | ✅ Works                          | API endpoint accepts the residential exit.       |
| `google`     | ✅ Active (test before relying)   | Requires `RESIDENTIAL_PROXY_ENABLED=true`.       |
| `instagram`  | ✅ Active                         | Requires `RESIDENTIAL_PROXY_ENABLED=true`.       |
| `tiktok`     | ✅ Active                         | Requires `RESIDENTIAL_PROXY_ENABLED=true`.       |
| `facebook`   | ✅ Active                         | Routed via DuckDuckGo HTML for discovery.        |

The orchestration `select_for_query` filter and the boot-time
`Source`-registration hook both honour `requires_residential_proxy=True`
plus the `RESIDENTIAL_PROXY_ENABLED` env var; flipping the env to
`false` returns the system to the prior 6-plugin civic-data MVP without
code changes.

## Concurrency tuning for a single-IP pool

`WORKER_CONCURRENCY` defaulted to 4 when the pool had 10 rotating exits
— each worker had a different fingerprint. With one residential IP, four
parallel workers all share the same fingerprint and ban risk compounds.
Recommend `WORKER_CONCURRENCY=2` until per-domain rate-limits are
modelled. (Tracked separately as a follow-up issue.)

## Tech debt registered

| Issue | What it tracks                                                              |
|-------|------------------------------------------------------------------------------|
| #196  | Restore Playwright SERP fallback for Google + the social-media scrapers.    |
| #203  | Automated egress-IP smoke test (currently manual).                           |
| #204  | CI grep gate forbidding direct `requests`/`httpx` imports in `workers/scrapers/`. |
| #206  | Live demo: validate proxy-cheap residential IP via Instagram + Facebook.    |
| #207  | Per-domain delay multipliers (Instagram/Facebook may want longer delays).   |
| #208  | Lower default `WORKER_CONCURRENCY` for single-IP pool.                       |

## Why not in-tree (Tor or self-hosted)

We initially scoped a `dperson/torproxy` container under a `proxy-tor`
compose profile — the appeal was zero signup, fully self-contained.
Integration testing showed Tor bootstrap fails on networks that block
Tor entry guards (dev network here, very common on Brazilian ISPs).
Pivoted to the external-provider approach because it works on any
network. Tor remains a viable option on networks that allow it; an
operator can run the image out-of-band and point `PROXY_POOL_URLS` at
its Privoxy bridge — we just don't ship the compose service.

## Related code

- Pool + filter: `workers/shared/proxy_pool.py`, `workers/shared/registry.py`.
- Plugin metadata: `requires_residential_proxy` flag in
  `workers/shared/base_scraper.py`.
- Per-request delay: `workers/shared/proxy_client.py:_apply_request_delay`.
- Fan-out stagger between Celery dispatches remains separate in
  `backend/src/orchestration/service.py` (`ORCH_FANOUT_STAGGER_MS`).
- Boot hook: `workers/celery_app.py:_bootstrap_plugins`.
- Env knobs: `.env.example` — `PROXY_POOL_URLS`, `ANONYMITY_REQUIRED`,
  `RESIDENTIAL_PROXY_ENABLED`, `SCRAPE_MIN_DELAY_MS`,
  `SCRAPE_MAX_DELAY_MS`, `SCRAPE_DOMAIN_MULTIPLIERS`.
