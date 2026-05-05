"""Unit tests for ProxyClient — issue #24."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest

from workers.shared.proxy_client import (
    MAX_PROXY_HOPS,
    AnonymityRequiredError,
    ProxyClient,
    ProxyExhaustedError,
)
from workers.shared.proxy_pool import ProxyLease, ProxyPool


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
