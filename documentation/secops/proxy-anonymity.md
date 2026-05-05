# Proxy Anonymity — MVP via Free Datacenter Pool, Production Path via Residential

This doc captures **how the proxy pool works today** (free-tier datacenter
provider) and **what's deferred** (residential pool via #198) so other
teams can plan around the gap without re-deriving the answer from the
codebase.

> **TL;DR**
> - Sign up for a free-tier datacenter proxy provider (Webshare's 10 free
>   IPs is the documented choice; any HTTP proxy provider works).
> - Paste the proxy URLs into `PROXY_POOL_URLS` (comma-separated) or
>   into `secret/osint/proxy_pool` in Vault. Restart workers.
> - Civic-data scrapers (Wikipedia, DOU, DODF, Jusbrasil, LinkedIn, Kwai)
>   work today through any datacenter pool.
> - Google + Instagram + TikTok + Facebook are **filtered out** of the
>   active source set until `RESIDENTIAL_PROXY_ENABLED=true` (after
>   #198 contracts a residential provider).
> - The filter is automatic: `requires_residential_proxy=True` plugins
>   get skipped at boot-time `Source` registration **and** at the
>   `select_for_query` orchestration filter.

## Why this MVP, not Tor

We considered Tor (free, no signup) but it failed integration testing on
the dev network — Tor entry guards are blocked by some ISPs and the
bootstrap stuck at 5%. A free-tier datacenter pool works on any network
because it's just a regular HTTP proxy. The residential procurement
track in #198 doesn't change either way.

`#23` and `#24` shipped the proxy-pool plumbing (`workers/shared/proxy_pool.py`,
`ProxyClient`, UA rotation, auto-park, recovery loop). What was missing
was a *provider*. This doc plugs that gap with a free-tier option.

> **Existing dev creds:** the team's current Webshare free-tier
> credentials live in `documentation/secops/proxy-credentials.local.md`,
> which is gitignored via the `*.local.md` pattern. It contains the 10
> proxy URLs, a copy-paste env var, and a smoke-test script. Check
> `git check-ignore -v <file>` if you ever see it in `git status` —
> credentials must never be committed.

## Quick start (Webshare free tier)

1. Sign up at <https://www.webshare.io/> with an email (no credit card).
   The free tier gives you 10 static datacenter proxies.
2. From the Webshare dashboard, copy the proxy list. Each entry looks like
   `http://<user>:<pass>@p.webshare.io:<port>` — 10 different ports.
3. Paste them comma-separated into your `.env`:

   ```bash
   PROXY_POOL_URLS=http://user:pass@p.webshare.io:80,http://user:pass@p.webshare.io:81,...
   ```

4. Restart workers: `docker compose up -d workers`. The workers' boot log
   should show `proxy_pool_loaded` with `proxy_count=10`.
5. (Production hygiene) flip `ANONYMITY_REQUIRED=true` so a regression
   that empties the pool fails closed instead of silently leaking the
   host IP.

## Architecture

```
                    ┌────────────────────────┐
                    │ workers (scraper-net)  │
                    │   ProxyClient          │
                    │   ProxyPool            │
                    └──────────┬─────────────┘
                               │ HTTP via PROXY_POOL_URLS (round-robin)
                               ▼
                    ┌────────────────────────┐
                    │ External proxy provider│
                    │   (Webshare or similar)│
                    │   10 distinct exit IPs │
                    └──────────┬─────────────┘
                               │
                               ▼
                          target site
```

`ProxyPool.lease()` round-robins across the configured URLs; `ProxyClient`
rotates User-Agent per request from the curated 50+ fingerprint pool;
failing proxies auto-park after 5 consecutive failures and the recovery
beat task probes them back to life every 5 minutes. None of this care
about which provider supplies the URLs — we can pivot to a different
free tier or to the residential pool by editing one env var.

## What works through a free datacenter pool

| Scraper      | Status via free datacenter MVP | Notes                                                 |
|--------------|-------------------------------|-------------------------------------------------------|
| `wikipedia`  | ✅ Works                       | MediaWiki API doesn't ASN-block.                      |
| `dou`        | ✅ Works                       | Brazilian gov't site; no datacenter blocklist.        |
| `dodf`       | ✅ Works                       | Same as DOU.                                          |
| `jusbrasil`  | ✅ Works                       | Occasional CAPTCHAs; generally passes.                |
| `linkedin`   | ✅ Works                       | Public profile pages render.                          |
| `kwai`       | ✅ Works                       | API endpoint accepts datacenter exits.                |
| `google`     | ⚠️  **Probably works**         | Datacenter ASNs are sometimes flagged; test first.    |
| `instagram`  | ❌ Blocked                     | Aggressive datacenter ASN detection. **Filtered.**    |
| `tiktok`     | ❌ Blocked                     | Same. **Filtered.**                                   |
| `facebook`   | ❌ Blocked                     | Same. **Filtered.**                                   |

For now Google sits behind `requires_residential_proxy=True` so it's
filtered out by default — flip the flag in `workers/scrapers/google_scraper.py`
once you've actually tested it through your provider.

Filtered plugins are still in the in-memory `_REGISTRY` (so unit tests
see them), but `list_active_plugins()` and `select_for_query()` skip
them while `RESIDENTIAL_PROXY_ENABLED` is unset / false. The boot hook
in `workers/celery_app.py` doesn't register their `Source` rows either,
so the admin dashboard won't show permanently-BROKEN entries.

## Production upgrade path (TODO via #198)

When the contracted ICP-Brasil-homologated **residential** provider lands,
two things flip:

1. **`PROXY_POOL_URLS`** (or `secret/osint/proxy_pool` in Vault) gets
   the residential proxy list — replace the Webshare URLs.
2. **`RESIDENTIAL_PROXY_ENABLED=true`** — re-enables Instagram, TikTok,
   Facebook (and unflagged Google). Their `Source` rows are upserted by
   the workers boot hook on the next restart; the orchestration filter
   stops dropping them.

No code changes required for the upgrade — only env vars + a workers
restart.

## Tech debt registered

| Issue | What it tracks                                                              |
|-------|------------------------------------------------------------------------------|
| #198  | Procure ICP-Brasil-homologated **residential** proxy provider.               |
| #196  | Restore Playwright SERP fallback for Google + the social-media scrapers.    |
| #203  | Automated egress-IP smoke test (currently manual).                           |
| #204  | CI grep gate forbidding direct `requests`/`httpx` imports in `workers/scrapers/`. |

## Why not in-tree (Tor or self-hosted)

We initially scoped a `dperson/torproxy` container under a `proxy-tor`
compose profile — the appeal was zero signup, fully self-contained.
Integration testing showed Tor bootstrap fails on networks that block
Tor entry guards (dev network here, very common on Brazilian ISPs).
Pivoted to the external-provider approach because it works on any
network and the operator overhead (one signup) is minor. Tor remains a
viable option on networks that allow it; an operator can run the image
out-of-band and point `PROXY_POOL_URLS` at its Privoxy bridge — we just
don't ship the compose service after testing showed it unreliable.

## Related code

- Pool + filter: `workers/shared/proxy_pool.py`, `workers/shared/registry.py`.
- Plugin metadata: `requires_residential_proxy` flag in
  `workers/shared/base_scraper.py`.
- Boot hook: `workers/celery_app.py:_bootstrap_plugins`.
- Env knobs: `.env.example` — `PROXY_POOL_URLS`, `ANONYMITY_REQUIRED`,
  `RESIDENTIAL_PROXY_ENABLED`.
