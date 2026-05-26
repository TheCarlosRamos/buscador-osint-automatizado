"""Sole HTTP client allowed in worker code (issue #24).

All scraper plugins MUST go through :class:`ProxyClient` for outbound
network IO. Direct ``requests``, ``httpx``, or ``urllib`` use is forbidden
in ``workers/scrapers/`` (enforced by code review + a CI grep gate).

Per-request behaviour:

- Lease one proxy from :class:`ProxyPool` (round-robin, parked-skipping).
- Pick a random User-Agent from the curated pool.
- On HTTP 403 / connection error / timeout: report failure to the pool,
  retry with the next proxy. Up to :data:`MAX_PROXY_HOPS` attempts.
- On 5 consecutive failures of one proxy → pool parks it.
- ``ANONYMITY_REQUIRED=true`` makes the client fail closed when the pool
  yields a direct-request lease — production safety net.
"""

from __future__ import annotations

import json
import os
import random
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
import structlog

from workers.shared.proxy_pool import ProxyLease, ProxyPool

logger = structlog.get_logger(__name__)

# Issue #24: how many proxies to try before raising. Three is generous
# enough to ride through transient blips without burning the whole pool
# on a single bad request.
MAX_PROXY_HOPS = 3

# Default per-request timeout. The previous prototype hard-coded 20s in
# ``web_crawlers_/backend/workers/tasks.py``; matching it keeps porting
# straightforward.
DEFAULT_TIMEOUT_S = 10.0

# Per-request jitter delay defaults. With a single static residential exit
# IP (post-Webshare migration) every request shares the same fingerprint,
# so back-to-back hits at machine speed are the obvious ban signal. The
# ``SCRAPE_MIN_DELAY_MS`` / ``SCRAPE_MAX_DELAY_MS`` env vars override these
# baseline bounds; setting both to 0 disables the delay (used by the test
# suite). ``SCRAPE_DOMAIN_MULTIPLIERS`` can slow down selected domains
# further on top of the global baseline.
DEFAULT_MIN_DELAY_MS = 1500
DEFAULT_MAX_DELAY_MS = 4500
DEFAULT_DOMAIN_DELAY_MULTIPLIERS = {
    "instagram.com": 2.0,
    "facebook.com": 2.0,
    "html.duckduckgo.com": 2.0,
    "tiktok.com": 2.0,
    "google.com": 1.5,
}
DOMAIN_DELAY_MULTIPLIERS_ENV = "SCRAPE_DOMAIN_MULTIPLIERS"


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        logger.warning("invalid_int_env_var", name=name, value=raw, fallback=default)
        return default


def _env_domain_delay_multipliers() -> dict[str, float]:
    """Return the built-in domain multipliers overlaid with env overrides."""
    raw = os.environ.get(DOMAIN_DELAY_MULTIPLIERS_ENV, "").strip()
    multipliers = dict(DEFAULT_DOMAIN_DELAY_MULTIPLIERS)
    if not raw:
        return multipliers

    try:
        overrides = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning(
            "invalid_json_env_var",
            name=DOMAIN_DELAY_MULTIPLIERS_ENV,
            value=raw,
            fallback=DEFAULT_DOMAIN_DELAY_MULTIPLIERS,
        )
        return multipliers

    if not isinstance(overrides, dict):
        logger.warning(
            "invalid_domain_delay_multiplier_env_var",
            name=DOMAIN_DELAY_MULTIPLIERS_ENV,
            value=raw,
            fallback=DEFAULT_DOMAIN_DELAY_MULTIPLIERS,
        )
        return multipliers

    for domain, factor in overrides.items():
        if not isinstance(domain, str) or not domain.strip():
            logger.warning(
                "invalid_domain_delay_multiplier_key",
                name=DOMAIN_DELAY_MULTIPLIERS_ENV,
                key=domain,
            )
            continue

        try:
            factor_value = float(factor)
        except (TypeError, ValueError):
            logger.warning(
                "invalid_domain_delay_multiplier_value",
                name=DOMAIN_DELAY_MULTIPLIERS_ENV,
                domain=domain,
                value=factor,
            )
            continue

        if factor_value < 0:
            logger.warning(
                "negative_domain_delay_multiplier_value",
                name=DOMAIN_DELAY_MULTIPLIERS_ENV,
                domain=domain,
                value=factor_value,
            )
            continue

        multipliers[domain.strip().lower()] = factor_value

    return multipliers


@dataclass(frozen=True)
class ProxyResponse:
    """Lightweight Response shape that mirrors the subset of httpx.Response
    that the migrated scrapers actually use.
    """

    status_code: int
    text: str
    content: bytes
    url: str
    headers: dict[str, str]

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 400


class AnonymityRequiredError(RuntimeError):
    """Raised when ``ANONYMITY_REQUIRED=true`` and no proxy is available."""


class ProxyExhaustedError(RuntimeError):
    """All :data:`MAX_PROXY_HOPS` attempts failed — caller decides what to do."""


class ProxyClient:
    """Proxy-aware HTTP client. Constructed once per worker process."""

    def __init__(
        self,
        pool: ProxyPool,
        *,
        timeout: float = DEFAULT_TIMEOUT_S,
        anonymity_required: bool | None = None,
        min_delay_ms: int | None = None,
        max_delay_ms: int | None = None,
    ) -> None:
        self._pool = pool
        self._timeout = timeout
        # Default mirrors the env var so the constructor stays explicit-friendly
        # for unit tests while production picks up the prod-safe behaviour.
        self._anonymity_required = (
            anonymity_required
            if anonymity_required is not None
            else os.environ.get("ANONYMITY_REQUIRED", "").lower() == "true"
        )
        # Same env-vs-ctor pattern: tests pass explicit bounds (often 0/0 to
        # skip sleeping), production reads SCRAPE_MIN_DELAY_MS / SCRAPE_MAX_DELAY_MS.
        self._min_delay_ms = (
            min_delay_ms if min_delay_ms is not None else _env_int("SCRAPE_MIN_DELAY_MS", DEFAULT_MIN_DELAY_MS)
        )
        self._max_delay_ms = (
            max_delay_ms if max_delay_ms is not None else _env_int("SCRAPE_MAX_DELAY_MS", DEFAULT_MAX_DELAY_MS)
        )
        if self._max_delay_ms < self._min_delay_ms:
            self._max_delay_ms = self._min_delay_ms
        self._domain_delay_multipliers = _env_domain_delay_multipliers()

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def get(self, url: str, **kwargs: Any) -> ProxyResponse:
        return self._request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> ProxyResponse:
        return self._request("POST", url, **kwargs)

    def screenshot(self, url: str, *, wait_ms: int = 1500) -> bytes:
        """Render ``url`` via Playwright through the leased proxy.

        Only available on the headed image (``Dockerfile.headed``). Slim
        image scrapers must declare ``needs_browser=False`` and never call
        this. Returns PNG bytes.
        """
        return self._render(url, wait_ms=wait_ms, mode="screenshot")

    def render(self, url: str, *, wait_ms: int = 1500) -> str:
        """Render ``url`` via Playwright through the leased proxy and return HTML.

        Counterpart to :meth:`screenshot` for browser-fallback scrapers
        (Google SERP, Instagram, TikTok, Facebook) that need to parse the
        post-JS DOM rather than capture a PNG. Same headed-image
        requirement: caller must declare ``needs_browser=True`` and the
        task must be routed to ``scrapers-headed``.
        """
        return self._render(url, wait_ms=wait_ms, mode="html")

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _render(self, url: str, *, wait_ms: int, mode: str) -> Any:
        """Shared Playwright launch path for :meth:`screenshot` and :meth:`render`."""
        try:
            from playwright.sync_api import sync_playwright  # noqa: PLC0415
        except ImportError as exc:
            raise RuntimeError(
                f"{mode}() requires the headed worker image (Playwright + Chromium). "
                "Set needs_browser=True on the @scraper_plugin decorator and route the "
                "task to the scrapers-headed queue.",
            ) from exc

        lease = self._lease_or_fail()
        proxy_kwargs: dict[str, Any] = {}
        if lease.proxy_url:
            proxy_kwargs["proxy"] = {"server": lease.proxy_url}

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
                    **proxy_kwargs,
                )
                context = None
                page = None
                try:
                    context = browser.new_context(user_agent=lease.user_agent)
                    # Hide ``navigator.webdriver`` — bot-detection on Google /
                    # Instagram / TikTok / Facebook reads this property and the
                    # prototype's Playwright path always patched it out.
                    context.add_init_script(
                        "Object.defineProperty(navigator,'webdriver',{get:()=>false})",
                    )
                    page = context.new_page()
                    page.goto(url, timeout=self._timeout * 1000)
                    page.wait_for_timeout(wait_ms)
                    payload = page.screenshot(full_page=True) if mode == "screenshot" else page.content()
                finally:
                    if page is not None:
                        page.close()
                    if context is not None:
                        context.close()
                    browser.close()
            self._pool.report_success(lease)
            return payload
        except Exception as exc:  # noqa: BLE001
            self._pool.report_failure(lease, reason=f"{mode}:{type(exc).__name__}")
            raise

    def _lease_or_fail(self) -> ProxyLease:
        """Lease one proxy. Fail closed when anonymity is mandatory."""
        lease = self._pool.lease()
        if lease.is_direct and self._anonymity_required:
            raise AnonymityRequiredError(
                "ANONYMITY_REQUIRED=true but no proxy is available — refusing to issue a direct request.",
            )
        return lease

    def _domain_delay_multiplier_for_url(self, url: str) -> float:
        """Return the best matching delay multiplier for ``url``.

        Exact host matches win, and suffix matches allow defaults such as
        ``instagram.com`` to cover ``www.instagram.com``.
        """
        host = (urlparse(url).hostname or "").lower()
        if not host:
            return 1.0

        for domain, factor in sorted(
            self._domain_delay_multipliers.items(),
            key=lambda item: len(item[0]),
            reverse=True,
        ):
            if host == domain or host.endswith(f".{domain}"):
                return factor
        return 1.0

    def _apply_request_delay(self, url: str) -> None:
        """Sleep a random duration in the multiplied delay window.

        Applied on every attempt (including retries) — bans hit hardest after
        consecutive failures, so ramping up the delay between rotations is
        what we want. Skipped entirely when both bounds are 0 (test path).
        """
        if self._min_delay_ms <= 0 and self._max_delay_ms <= 0:
            return
        multiplier = self._domain_delay_multiplier_for_url(url)
        min_delay_ms = self._min_delay_ms * multiplier
        max_delay_ms = self._max_delay_ms * multiplier
        if min_delay_ms <= 0 and max_delay_ms <= 0:
            return
        delay_ms = random.uniform(min_delay_ms, max_delay_ms)  # noqa: S311
        time.sleep(delay_ms / 1000.0)

    def _request(self, method: str, url: str, **kwargs: Any) -> ProxyResponse:
        last_exc: Exception | None = None
        for attempt in range(MAX_PROXY_HOPS):
            lease = self._lease_or_fail()
            self._apply_request_delay(url)
            headers = dict(kwargs.pop("headers", {}) or {})
            headers.setdefault("User-Agent", lease.user_agent)

            client_kwargs: dict[str, Any] = {"timeout": self._timeout}
            if lease.proxy_url:
                # httpx 0.27+ passes proxy via ``proxy=`` for both http/https.
                client_kwargs["proxy"] = lease.proxy_url

            try:
                with httpx.Client(**client_kwargs) as client:
                    response = client.request(method, url, headers=headers, **kwargs)

                if response.status_code == 403:
                    # Treat 403 as a proxy-level signal (target blocked the
                    # exit IP) rather than a client-side error — rotate.
                    self._pool.report_failure(lease, reason="http_403")
                    last_exc = httpx.HTTPStatusError(
                        f"403 Forbidden on attempt {attempt + 1}",
                        request=response.request,
                        response=response,
                    )
                    continue

                self._pool.report_success(lease)
                return ProxyResponse(
                    status_code=response.status_code,
                    text=response.text,
                    content=response.content,
                    url=str(response.url),
                    headers=dict(response.headers),
                )

            except (httpx.RequestError, httpx.HTTPStatusError) as exc:
                self._pool.report_failure(lease, reason=type(exc).__name__)
                last_exc = exc
                logger.warning(
                    "proxy_request_failed",
                    method=method,
                    url=url,
                    attempt=attempt + 1,
                    proxy_id=lease.proxy_id,
                    error=str(exc),
                )

        raise ProxyExhaustedError(
            f"All {MAX_PROXY_HOPS} proxy attempts failed for {method} {url}: {last_exc}",
        ) from last_exc
