"""Unit tests for ProxyClient — issue #24."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import httpx
import pytest

from workers.shared.proxy_client import (
    DEFAULT_MAX_DELAY_MS,
    DEFAULT_MIN_DELAY_MS,
    MAX_PROXY_HOPS,
    AnonymityRequiredError,
    ProxyClient,
    ProxyExhaustedError,
)
from workers.shared.proxy_pool import ProxyLease, ProxyPool


@pytest.fixture(autouse=True)
def _zero_request_delay(monkeypatch):
    """Default to no per-request delay so the test suite stays fast.

    Tests that exercise the delay explicitly override these env vars or
    pass ``min_delay_ms`` / ``max_delay_ms`` ctor kwargs.
    """
    monkeypatch.setenv("SCRAPE_MIN_DELAY_MS", "0")
    monkeypatch.setenv("SCRAPE_MAX_DELAY_MS", "0")


def _stub_pool(*, leases: list[ProxyLease] | None = None) -> MagicMock:
    """A ProxyPool double whose ``lease`` returns the next configured value."""
    pool = MagicMock(spec=ProxyPool)
    seq = list(
        leases
        or [
            ProxyLease(proxy_id="p1", proxy_url="http://p1:8080", user_agent="UA"),
        ]
    )
    pool.lease.side_effect = lambda: seq.pop(0) if seq else seq[-1] if seq else None
    return pool


@pytest.mark.unit
class TestSuccessPath:
    def test_get_returns_response_on_200(self):
        pool = _stub_pool()
        client = ProxyClient(pool, anonymity_required=False)

        mock_response = MagicMock(
            status_code=200,
            text="hello",
            content=b"hello",
            url="http://target",
            headers={"content-type": "text/plain"},
            request=MagicMock(),
        )

        with patch("httpx.Client") as MockClient:
            instance = MockClient.return_value.__enter__.return_value
            instance.request.return_value = mock_response

            response = client.get("http://target")

        assert response.status_code == 200
        assert response.text == "hello"
        assert response.ok is True
        pool.report_success.assert_called_once()


@pytest.mark.unit
class TestFailurePath:
    def test_403_triggers_proxy_rotation(self):
        leases = [
            ProxyLease(proxy_id="p1", proxy_url="http://p1", user_agent="UA"),
            ProxyLease(proxy_id="p2", proxy_url="http://p2", user_agent="UA"),
        ]
        pool = _stub_pool(leases=leases)
        client = ProxyClient(pool, anonymity_required=False)

        forbidden = MagicMock(status_code=403, request=MagicMock())
        ok = MagicMock(
            status_code=200,
            text="ok",
            content=b"ok",
            url="http://target",
            headers={},
            request=MagicMock(),
        )

        responses = [forbidden, ok]

        with patch("httpx.Client") as MockClient:
            instance = MockClient.return_value.__enter__.return_value
            instance.request.side_effect = lambda *a, **kw: responses.pop(0)

            response = client.get("http://target")

        assert response.status_code == 200
        # First proxy reported failure (403), second reported success.
        pool.report_failure.assert_called_once()
        pool.report_success.assert_called_once()

    def test_request_error_rotates_proxies(self):
        leases = [
            ProxyLease(proxy_id=f"p{i}", proxy_url=f"http://p{i}", user_agent="UA") for i in range(MAX_PROXY_HOPS)
        ]
        pool = _stub_pool(leases=leases)
        client = ProxyClient(pool, anonymity_required=False)

        with patch("httpx.Client") as MockClient:
            instance = MockClient.return_value.__enter__.return_value
            instance.request.side_effect = httpx.ConnectError("boom")

            with pytest.raises(ProxyExhaustedError):
                client.get("http://target")

        assert pool.report_failure.call_count == MAX_PROXY_HOPS

    def test_anonymity_required_fails_when_pool_yields_direct(self):
        pool = MagicMock(spec=ProxyPool)
        pool.lease.return_value = ProxyLease(proxy_id=None, proxy_url=None, user_agent="UA")

        client = ProxyClient(pool, anonymity_required=True)
        with pytest.raises(AnonymityRequiredError):
            client.get("http://target")

    def test_direct_lease_allowed_in_dev_mode(self):
        pool = MagicMock(spec=ProxyPool)
        pool.lease.return_value = ProxyLease(proxy_id=None, proxy_url=None, user_agent="UA")

        client = ProxyClient(pool, anonymity_required=False)
        mock_response = MagicMock(
            status_code=200,
            text="x",
            content=b"x",
            url="http://t",
            headers={},
            request=MagicMock(),
        )
        with patch("httpx.Client") as MockClient:
            instance = MockClient.return_value.__enter__.return_value
            instance.request.return_value = mock_response
            assert client.get("http://t").ok is True


@pytest.mark.unit
class TestUserAgentRotation:
    def test_ua_from_lease_overrides_default(self):
        pool = _stub_pool(
            leases=[ProxyLease(proxy_id="p", proxy_url="http://p", user_agent="My-Custom-UA/1.0")],
        )
        client = ProxyClient(pool, anonymity_required=False)

        captured_headers: dict[str, str] = {}
        mock_response = MagicMock(
            status_code=200,
            text="",
            content=b"",
            url="http://t",
            headers={},
            request=MagicMock(),
        )

        def capture_request(method, url, headers=None, **kw):
            captured_headers.update(headers or {})
            return mock_response

        with patch("httpx.Client") as MockClient:
            instance = MockClient.return_value.__enter__.return_value
            instance.request.side_effect = capture_request
            client.get("http://t")

        assert captured_headers["User-Agent"] == "My-Custom-UA/1.0"

    def test_explicit_ua_in_kwargs_wins(self):
        pool = _stub_pool(
            leases=[ProxyLease(proxy_id="p", proxy_url="http://p", user_agent="Pool-UA")],
        )
        client = ProxyClient(pool, anonymity_required=False)

        captured: dict[str, str] = {}
        mock_response = MagicMock(
            status_code=200,
            text="",
            content=b"",
            url="http://t",
            headers={},
            request=MagicMock(),
        )

        def capture_request(method, url, headers=None, **kw):
            captured.update(headers or {})
            return mock_response

        with patch("httpx.Client") as MockClient:
            instance = MockClient.return_value.__enter__.return_value
            instance.request.side_effect = capture_request
            client.get("http://t", headers={"User-Agent": "Caller-UA"})

        # setdefault means the lease UA is only applied when caller didn't pass one.
        assert captured["User-Agent"] == "Caller-UA"


@pytest.mark.unit
class TestRequestDelay:
    """Per-request anti-ban jitter delay (added with the proxy-cheap migration).

    With a single static residential exit IP, back-to-back machine-speed
    requests are the obvious ban signal. Every attempt — including retries
    after 403/connection failures — sleeps a random duration in
    ``[SCRAPE_MIN_DELAY_MS, SCRAPE_MAX_DELAY_MS]`` before issuing the call.
    """

    def _ok_response(self) -> MagicMock:
        return MagicMock(
            status_code=200,
            text="ok",
            content=b"ok",
            url="http://t",
            headers={},
            request=MagicMock(),
        )

    def test_request_applies_delay_within_bounds(self):
        pool = _stub_pool()
        client = ProxyClient(pool, anonymity_required=False, min_delay_ms=100, max_delay_ms=200)

        with (
            patch("workers.shared.proxy_client.time.sleep") as mock_sleep,
            patch("workers.shared.proxy_client.random.uniform", return_value=150.0) as mock_uniform,
            patch("httpx.Client") as MockClient,
        ):
            MockClient.return_value.__enter__.return_value.request.return_value = self._ok_response()
            client.get("http://t")

        mock_uniform.assert_called_once_with(100, 200)
        mock_sleep.assert_called_once_with(0.150)

    @pytest.mark.parametrize(
        ("url", "expected_bounds"),
        [
            ("https://www.instagram.com/openai/", (200.0, 400.0)),
            ("https://m.facebook.com/story.php?id=1", (200.0, 400.0)),
            ("https://html.duckduckgo.com/html/?q=facebook", (200.0, 400.0)),
            ("https://www.tiktok.com/@openai", (200.0, 400.0)),
            ("https://www.google.com/search?q=osint", (150.0, 300.0)),
        ],
    )
    def test_default_domain_multipliers_apply_by_host(self, url, expected_bounds):
        pool = _stub_pool()
        client = ProxyClient(pool, anonymity_required=False, min_delay_ms=100, max_delay_ms=200)

        with (
            patch("workers.shared.proxy_client.time.sleep") as mock_sleep,
            patch("workers.shared.proxy_client.random.uniform", return_value=expected_bounds[0]) as mock_uniform,
            patch("httpx.Client") as MockClient,
        ):
            MockClient.return_value.__enter__.return_value.request.return_value = self._ok_response()
            client.get(url)

        mock_uniform.assert_called_once_with(*expected_bounds)
        mock_sleep.assert_called_once_with(expected_bounds[0] / 1000.0)

    def test_request_applies_delay_on_every_retry(self):
        leases = [
            ProxyLease(proxy_id=f"p{i}", proxy_url=f"http://p{i}", user_agent="UA") for i in range(MAX_PROXY_HOPS)
        ]
        pool = _stub_pool(leases=leases)
        client = ProxyClient(pool, anonymity_required=False, min_delay_ms=10, max_delay_ms=10)

        with (
            patch("workers.shared.proxy_client.time.sleep") as mock_sleep,
            patch("httpx.Client") as MockClient,
        ):
            MockClient.return_value.__enter__.return_value.request.side_effect = httpx.ConnectError("boom")
            with pytest.raises(ProxyExhaustedError):
                client.get("http://t")

        # One sleep per attempt — bans hit hardest after consecutive failures
        # so the delay must apply on every rotation, not just the first call.
        assert mock_sleep.call_count == MAX_PROXY_HOPS

    def test_domain_multiplier_override_from_env(self, monkeypatch):
        monkeypatch.setenv(
            "SCRAPE_DOMAIN_MULTIPLIERS",
            json.dumps({"wikipedia.org": 0.5, "google.com": 3.0}),
        )
        pool = _stub_pool()
        client = ProxyClient(pool, anonymity_required=False, min_delay_ms=100, max_delay_ms=200)

        with (
            patch("workers.shared.proxy_client.time.sleep") as mock_sleep,
            patch("workers.shared.proxy_client.random.uniform", return_value=50.0) as mock_uniform,
            patch("httpx.Client") as MockClient,
        ):
            MockClient.return_value.__enter__.return_value.request.return_value = self._ok_response()
            client.get("https://www.wikipedia.org/wiki/OSINT")

        assert client._domain_delay_multipliers["instagram.com"] == 2.0
        assert client._domain_delay_multipliers["google.com"] == 3.0
        assert client._domain_delay_multipliers["wikipedia.org"] == 0.5
        mock_uniform.assert_called_once_with(50.0, 100.0)
        mock_sleep.assert_called_once_with(0.050)

    def test_unknown_domain_uses_base_delay_multiplier(self):
        pool = _stub_pool()
        client = ProxyClient(pool, anonymity_required=False, min_delay_ms=100, max_delay_ms=200)

        with (
            patch("workers.shared.proxy_client.time.sleep") as mock_sleep,
            patch("workers.shared.proxy_client.random.uniform", return_value=125.0) as mock_uniform,
            patch("httpx.Client") as MockClient,
        ):
            MockClient.return_value.__enter__.return_value.request.return_value = self._ok_response()
            client.get("https://www.wikipedia.org/wiki/Open_source_intelligence")

        mock_uniform.assert_called_once_with(100.0, 200.0)
        mock_sleep.assert_called_once_with(0.125)

    def test_delay_bounds_from_env_when_ctor_args_omitted(self, monkeypatch):
        monkeypatch.setenv("SCRAPE_MIN_DELAY_MS", "750")
        monkeypatch.setenv("SCRAPE_MAX_DELAY_MS", "2250")
        pool = _stub_pool()
        client = ProxyClient(pool, anonymity_required=False)

        assert client._min_delay_ms == 750
        assert client._max_delay_ms == 2250

    def test_delay_zero_bounds_skip_sleep(self):
        pool = _stub_pool()
        client = ProxyClient(pool, anonymity_required=False, min_delay_ms=0, max_delay_ms=0)

        with (
            patch("workers.shared.proxy_client.time.sleep") as mock_sleep,
            patch("httpx.Client") as MockClient,
        ):
            MockClient.return_value.__enter__.return_value.request.return_value = self._ok_response()
            client.get("http://t")

        mock_sleep.assert_not_called()

    def test_default_bounds_when_env_unset(self, monkeypatch):
        monkeypatch.delenv("SCRAPE_MIN_DELAY_MS", raising=False)
        monkeypatch.delenv("SCRAPE_MAX_DELAY_MS", raising=False)
        pool = _stub_pool()
        client = ProxyClient(pool, anonymity_required=False)

        assert client._min_delay_ms == DEFAULT_MIN_DELAY_MS
        assert client._max_delay_ms == DEFAULT_MAX_DELAY_MS
