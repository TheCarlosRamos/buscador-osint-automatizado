#!/usr/bin/env python3
"""Smoke-test: proxy-cheap residential static IP end-to-end.

Run inside the **headed** worker (Playwright — Instagram/Facebook usam
``http_client.render``). O serviço ``workers`` slim não tem Chromium.

    docker compose --profile headed up -d redis vault postgres kafka kafka-init backend workers workers-headed
    docker compose exec workers-headed python workers/scripts/smoke_test_proxy.py

Só o passo (A) egress IP funciona no ``workers`` slim; (B) e (C) precisam do
``workers-headed``.

Or from the host (requires the workers virtualenv + ``pip install -e workers[headed]``):

    PROXY_POOL_URLS="http://..." RESIDENTIAL_PROXY_ENABLED=true \
        python workers/scripts/smoke_test_proxy.py

Prerequisites:
    - PROXY_POOL_URLS set to the proxy-cheap residential URL
    - RESIDENTIAL_PROXY_ENABLED=true
    - ANONYMITY_REQUIRED=true (recommended)

The script exercises:
    A) Egress IP confirmation via icanhazip.com
    B) Instagram hit + miss via run_scraper_plugin.apply()
    C) Facebook search via run_scraper_plugin.apply()

Acceptance criteria (issue #206):
    - Egress IP matches the proxy-credentials.local.md IP
    - Instagram hit returns exists=True; miss returns []
    - Facebook returns >= 1 facebook.com profile URL
    - Per-call wall-clock >= 1.5s (anti-ban delay observable)
    - No 403s in worker structlog output
"""

from __future__ import annotations

import json
import os
import sys
import time

_OK = "\033[92m PASS \033[0m"  # noqa: S105
_FAIL = "\033[91m FAIL \033[0m"
_WARN = "\033[93m WARN \033[0m"
_HEADER = "\033[1m"
_RESET = "\033[0m"


def _banner(title: str) -> None:
    print(f"\n{_HEADER}{'=' * 60}")
    print(f"  {title}")
    print(f"{'=' * 60}{_RESET}\n")


def _check_env() -> bool:
    ok = True
    proxy_url = os.environ.get("PROXY_POOL_URLS", "")
    residential = os.environ.get("RESIDENTIAL_PROXY_ENABLED", "false").lower() == "true"
    anonymity = os.environ.get("ANONYMITY_REQUIRED", "false").lower() == "true"

    if not proxy_url:
        print(f"{_FAIL} PROXY_POOL_URLS is not set")
        ok = False
    else:
        masked = proxy_url.split("@")[-1] if "@" in proxy_url else "<set>"
        print(f"{_OK} PROXY_POOL_URLS → ...@{masked}")

    if not residential:
        print(f"{_FAIL} RESIDENTIAL_PROXY_ENABLED is not true")
        ok = False
    else:
        print(f"{_OK} RESIDENTIAL_PROXY_ENABLED=true")

    if not anonymity:
        print(f"{_WARN} ANONYMITY_REQUIRED is not true (recommended for production)")
    else:
        print(f"{_OK} ANONYMITY_REQUIRED=true")

    return ok


def _test_egress_ip() -> tuple[bool, str]:
    """(A) Egress IP confirmation."""
    _banner("A) Egress IP confirmation")
    from workers.shared.scraper_task import _get_proxy_client  # noqa: PLC0415

    client = _get_proxy_client()
    t0 = time.monotonic()
    try:
        r = client.get("https://ipv4.icanhazip.com", timeout=15.0)
        elapsed = time.monotonic() - t0
        ip = r.text.strip()
        print(f"  egress_ip = {ip}")
        print(f"  wall_clock = {elapsed:.2f}s")
        if elapsed >= 1.5:
            print(f"{_OK} Anti-ban delay observable (>= 1.5s)")
        else:
            print(f"{_WARN} Wall-clock < 1.5s — delay might be disabled")
        print(f"{_OK} Egress IP retrieved successfully")
        return True, ip
    except Exception as exc:
        print(f"{_FAIL} Egress IP check failed: {exc}")
        return False, ""


def _test_instagram_hit() -> bool:
    """(B.1) Instagram — known username."""
    _banner("B.1) Instagram — hit (username: 'instagram')")
    from workers.shared.scraper_task import run_scraper_plugin  # noqa: PLC0415

    t0 = time.monotonic()
    try:
        result = run_scraper_plugin.apply(
            args=["instagram", {"type": "NAME", "value": "instagram"}],
        ).get(timeout=120)
        elapsed = time.monotonic() - t0
    except Exception as exc:
        print(f"{_FAIL} Instagram hit failed: {exc}")
        return False

    print(f"  wall_clock = {elapsed:.2f}s")
    print(f"  result = {json.dumps(result, indent=2, default=str)[:1000]}")

    if not result:
        print(f"{_FAIL} Instagram hit returned empty result")
        return False

    has_exists = False
    for item in result:
        raw = item.get("raw_payload", item)
        if raw.get("exists") is True:
            has_exists = True
            break

    if has_exists:
        print(f"{_OK} Instagram hit: exists=True found")
    else:
        print(f"{_FAIL} Instagram hit: no exists=True in results")

    if elapsed >= 1.5:
        print(f"{_OK} Anti-ban delay observable (>= 1.5s)")
    else:
        print(f"{_WARN} Wall-clock < 1.5s")

    return has_exists


def _test_instagram_miss() -> bool:
    """(B.2) Instagram — non-existent username."""
    _banner("B.2) Instagram — miss (username: 'zzz_not_a_real_user_xyz_123_abc')")
    from workers.shared.scraper_task import run_scraper_plugin  # noqa: PLC0415

    t0 = time.monotonic()
    try:
        result = run_scraper_plugin.apply(
            args=["instagram", {"type": "NAME", "value": "zzz_not_a_real_user_xyz_123_abc"}],
        ).get(timeout=120)
        elapsed = time.monotonic() - t0
    except Exception as exc:
        print(f"{_FAIL} Instagram miss failed: {exc}")
        return False

    print(f"  wall_clock = {elapsed:.2f}s")
    print(f"  result = {json.dumps(result, indent=2, default=str)[:500]}")

    if result == [] or result is None:
        print(f"{_OK} Instagram miss: returned empty list (expected)")
        return True
    else:
        print(f"{_FAIL} Instagram miss: expected [], got {len(result)} results")
        return False


def _test_facebook() -> bool:
    """(C) Facebook — public profile lookup."""
    _banner("C) Facebook — search 'Mark Zuckerberg'")
    from workers.shared.scraper_task import run_scraper_plugin  # noqa: PLC0415

    t0 = time.monotonic()
    try:
        result = run_scraper_plugin.apply(
            args=["facebook", {"type": "NAME", "value": "Mark Zuckerberg"}],
        ).get(timeout=120)
        elapsed = time.monotonic() - t0
    except Exception as exc:
        print(f"{_FAIL} Facebook search failed: {exc}")
        return False

    print(f"  wall_clock = {elapsed:.2f}s")

    fb_urls = []
    for item in result or []:
        raw = item.get("raw_payload", item)
        url = raw.get("url", "")
        if "facebook.com" in url:
            fb_urls.append(url)
            print(f"  → {url}")

    if len(fb_urls) >= 1:
        print(f"{_OK} Facebook returned {len(fb_urls)} profile URL(s)")
    else:
        print(f"{_FAIL} Facebook returned 0 facebook.com URLs")
        if result:
            print(f"  raw result: {json.dumps(result, indent=2, default=str)[:500]}")

    if elapsed >= 1.5:
        print(f"{_OK} Anti-ban delay observable (>= 1.5s)")
    else:
        print(f"{_WARN} Wall-clock < 1.5s")

    return len(fb_urls) >= 1


def main() -> int:
    _banner("Smoke-test: proxy-cheap residential IP (issue #206)")

    if not _check_env():
        print(f"\n{_FAIL} Environment not configured. See documentation/secops/proxy-anonymity.md")
        return 1

    results: dict[str, bool] = {}

    ok, egress_ip = _test_egress_ip()
    results["egress_ip"] = ok

    results["instagram_hit"] = _test_instagram_hit()
    results["instagram_miss"] = _test_instagram_miss()
    results["facebook"] = _test_facebook()

    _banner("Summary")
    all_passed = True
    for name, passed in results.items():
        status = _OK if passed else _FAIL
        print(f"  {status} {name}")
        if not passed:
            all_passed = False

    if egress_ip:
        print(f"\n  Egress IP: {egress_ip}")
        print("  Compare with documentation/secops/proxy-credentials.local.md")

    if all_passed:
        print(f"\n{_OK} All checks passed!")
        return 0
    else:
        print(f"\n{_FAIL} Some checks failed — see above")
        return 1


if __name__ == "__main__":
    sys.exit(main())
