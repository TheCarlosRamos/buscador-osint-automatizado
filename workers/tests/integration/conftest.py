"""Integration test fixtures — proxy pool and PCDF CIDR config."""

from __future__ import annotations

import os

import pytest

from workers.shared.pcdf_cidr import load_pcdf_cidr_blocks
from workers.shared.proxy_pool import ProxyPool, _normalise_proxy_entry


@pytest.fixture(autouse=True)
def _zero_request_delay(monkeypatch):
    """Keep integration tests fast — same pattern as unit conftest."""
    monkeypatch.setenv("SCRAPE_MIN_DELAY_MS", "0")
    monkeypatch.setenv("SCRAPE_MAX_DELAY_MS", "0")


@pytest.fixture
def proxy_pool_urls() -> str:
    """Configured proxy list; skip when unset (local dev without a proxy)."""
    urls = os.environ.get("PROXY_POOL_URLS", "").strip()
    if not urls:
        pytest.skip(
            "PROXY_POOL_URLS is not set — export a proxy URL to run anonymity integration tests. "
            "See documentation/secops/anonymity-verification.md",
        )
    return urls


@pytest.fixture
def proxy_pool(proxy_pool_urls: str) -> ProxyPool:
    """Real :class:`ProxyPool` built from ``PROXY_POOL_URLS`` (no Vault/Redis)."""
    entries = [_normalise_proxy_entry({"url": url.strip()}) for url in proxy_pool_urls.split(",") if url.strip()]
    if not entries:
        pytest.skip("PROXY_POOL_URLS is empty after parsing")
    return ProxyPool(proxies=entries, redis_client=None)


@pytest.fixture
def pcdf_cidr_blocks():
    return load_pcdf_cidr_blocks()
