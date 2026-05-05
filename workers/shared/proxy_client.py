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

import os
from dataclasses import dataclass
from typing import Any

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
        try:
            from playwright.sync_api import sync_playwright  # noqa: PLC0415
        except ImportError as exc:
            raise RuntimeError(
                "screenshot() requires the headed worker image (Playwright + Chromium). "
                "Set needs_browser=True on the @scraper_plugin decorator and route the "
                "task to the scrapers-headed queue.",
            ) from exc

        lease = self._lease_or_fail()
        proxy_kwargs: dict[str, Any] = {}
        if lease.proxy_url:
            proxy_kwargs["proxy"] = {"server": lease.proxy_url}

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(args=["--no-sandbox"], **proxy_kwargs)
                try:
                    context = browser.new_context(user_agent=lease.user_agent)
                    page = context.new_page()
                    page.goto(url, timeout=self._timeout * 1000)
                    page.wait_for_timeout(wait_ms)
                    png = page.screenshot(full_page=True)
                finally:
                    browser.close()
            self._pool.report_success(lease)
            return png
        except Exception as exc:  # noqa: BLE001
            self._pool.report_failure(lease, reason=f"screenshot:{type(exc).__name__}")
            raise

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _lease_or_fail(self) -> ProxyLease:
        """Lease one proxy. Fail closed when anonymity is mandatory."""
        lease = self._pool.lease()
        if lease.is_direct and self._anonymity_required:
            raise AnonymityRequiredError(
                "ANONYMITY_REQUIRED=true but no proxy is available — refusing to issue a direct request.",
            )
        return lease

    def _request(self, method: str, url: str, **kwargs: Any) -> ProxyResponse:
        last_exc: Exception | None = None
        for attempt in range(MAX_PROXY_HOPS):
            lease = self._lease_or_fail()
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
