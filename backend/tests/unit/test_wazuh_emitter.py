"""Unit tests for the Wazuh emitter — issue #83 (and #23 scraper_broken).

Covered:
- ``noop`` transport: no webhook call.
- ``webhook`` transport with a missing URL: warns, no call.
- ``webhook`` transport: ``urlopen`` is called once with the right URL, headers, body.
- Webhook delivery failure (URLError, timeout, OS error): swallowed; emitter does not raise.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from urllib import error as urllib_error

import pytest

from src.core.config import SIEMSettings
from src.observability.wazuh import WazuhEmitter

pytestmark = pytest.mark.unit


def _payload_kwargs() -> dict[str, Any]:
    return {
        "user_id": 42,
        "email": "alice@pcdf.example.com",
        "ip": "203.0.113.42",
        "user_agent": "pytest/1.0",
        "failed_count": 5,
        "locked_until": datetime(2026, 5, 1, 12, 0, tzinfo=UTC),
    }


def test_noop_transport_does_not_open_url(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []

    def _fail_if_called(*args: Any, **kwargs: Any) -> Any:
        calls.append((args, kwargs))
        raise AssertionError("urlopen must not be called when transport=noop")

    monkeypatch.setattr("src.observability.wazuh.urllib_request.urlopen", _fail_if_called)

    emitter = WazuhEmitter(SIEMSettings(transport="noop", webhook_url="http://unused"))
    emitter.emit_account_lockout(**_payload_kwargs())

    assert calls == []


def test_webhook_transport_posts_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class _FakeResponse:
        status = 200

        def __enter__(self) -> _FakeResponse:
            return self

        def __exit__(self, *exc: Any) -> None:
            return None

    def _fake_urlopen(req: Any, timeout: float) -> _FakeResponse:
        captured["url"] = req.full_url
        captured["headers"] = dict(req.header_items())
        captured["method"] = req.get_method()
        captured["body"] = req.data
        captured["timeout"] = timeout
        return _FakeResponse()

    monkeypatch.setattr("src.observability.wazuh.urllib_request.urlopen", _fake_urlopen)

    settings = SIEMSettings(
        transport="webhook",
        webhook_url="https://wazuh.example.com/integrations/osint",
        webhook_timeout_seconds=1.5,
    )
    emitter = WazuhEmitter(settings)
    emitter.emit_account_lockout(**_payload_kwargs())

    assert captured["url"] == "https://wazuh.example.com/integrations/osint"
    assert captured["method"] == "POST"
    assert captured["timeout"] == 1.5
    # Header keys are normalized to title case by urllib.
    assert any(k.lower() == "content-type" and v == "application/json" for k, v in captured["headers"].items())

    body = json.loads(captured["body"].decode("utf-8"))
    assert body["event"] == "account_locked"
    assert body["user_id"] == 42
    assert body["email"] == "alice@pcdf.example.com"
    assert body["source_ip"] == "203.0.113.42"
    assert body["failed_login_count"] == 5
    assert body["locked_until"] == "2026-05-01T12:00:00+00:00"


def test_webhook_transport_with_empty_url_skips_post(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail_if_called(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("urlopen must not be called when webhook_url is empty")

    monkeypatch.setattr("src.observability.wazuh.urllib_request.urlopen", _fail_if_called)

    emitter = WazuhEmitter(SIEMSettings(transport="webhook", webhook_url=""))
    emitter.emit_account_lockout(**_payload_kwargs())  # must not raise


def test_webhook_failure_is_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise_url_error(req: Any, timeout: float) -> Any:
        raise urllib_error.URLError("Wazuh manager unreachable")

    monkeypatch.setattr("src.observability.wazuh.urllib_request.urlopen", _raise_url_error)

    emitter = WazuhEmitter(
        SIEMSettings(
            transport="webhook",
            webhook_url="https://wazuh.example.com/integrations/osint",
        )
    )
    emitter.emit_account_lockout(**_payload_kwargs())  # must not raise


def test_webhook_timeout_is_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise_timeout(req: Any, timeout: float) -> Any:
        raise TimeoutError("read timed out")

    monkeypatch.setattr("src.observability.wazuh.urllib_request.urlopen", _raise_timeout)

    emitter = WazuhEmitter(
        SIEMSettings(
            transport="webhook",
            webhook_url="https://wazuh.example.com/integrations/osint",
        )
    )
    emitter.emit_account_lockout(**_payload_kwargs())  # must not raise


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://attacker/", "javascript:alert(1)"])
def test_webhook_rejects_non_http_schemes(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail_if_called(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"urlopen must not be called for non-http(s) scheme: {url}")

    monkeypatch.setattr("src.observability.wazuh.urllib_request.urlopen", _fail_if_called)

    emitter = WazuhEmitter(SIEMSettings(transport="webhook", webhook_url=url))
    emitter.emit_account_lockout(**_payload_kwargs())


def _queue_growth_kwargs() -> dict[str, Any]:
    return {
        "queue_name": "scrapers",
        "depth": 1842,
        "ticks_above_threshold": 3,
        "growth_rate": 280.6,
    }


def test_queue_growth_noop_transport_does_not_open_url(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail_if_called(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("urlopen must not be called when transport=noop")

    monkeypatch.setattr("src.observability.wazuh.urllib_request.urlopen", _fail_if_called)

    emitter = WazuhEmitter(SIEMSettings(transport="noop", webhook_url="http://unused"))
    emitter.emit_queue_depth_growth(**_queue_growth_kwargs())


def test_queue_growth_webhook_posts_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class _FakeResponse:
        status = 200

        def __enter__(self) -> _FakeResponse:
            return self

        def __exit__(self, *exc: Any) -> None:
            return None

    def _fake_urlopen(req: Any, timeout: float) -> _FakeResponse:
        captured["body"] = req.data
        return _FakeResponse()

    monkeypatch.setattr("src.observability.wazuh.urllib_request.urlopen", _fake_urlopen)

    settings = SIEMSettings(transport="webhook", webhook_url="https://wazuh.example/integ")
    WazuhEmitter(settings).emit_queue_depth_growth(**_queue_growth_kwargs())

    body = json.loads(captured["body"].decode("utf-8"))
    assert body["event"] == "queue_depth_growth"
    assert body["queue_name"] == "scrapers"
    assert body["depth"] == 1842
    assert body["ticks_above_threshold"] == 3
    assert body["growth_rate"] == 280.6


def test_queue_growth_webhook_failure_is_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise(req: Any, timeout: float) -> Any:
        raise urllib_error.URLError("Wazuh manager unreachable")

    monkeypatch.setattr("src.observability.wazuh.urllib_request.urlopen", _raise)

    emitter = WazuhEmitter(SIEMSettings(transport="webhook", webhook_url="https://wazuh.example/integ"))
    emitter.emit_queue_depth_growth(**_queue_growth_kwargs())  # must not raise


# ---------------------------------------------------------------------------
# scraper_broken (issue #23)
# ---------------------------------------------------------------------------


def _scraper_broken_kwargs() -> dict[str, Any]:
    return {
        "source_name": "google",
        "last_failure_reason": "HTTP 503 from upstream",
        "success_rate": 0.42,
    }


def test_scraper_broken_noop_does_not_open_url(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("urlopen must not be called when transport=noop")

    monkeypatch.setattr("src.observability.wazuh.urllib_request.urlopen", _fail)

    emitter = WazuhEmitter(SIEMSettings(transport="noop", webhook_url="http://unused"))
    emitter.emit_scraper_broken(**_scraper_broken_kwargs())  # must not raise


def test_scraper_broken_webhook_posts_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class _FakeResponse:
        status = 200

        def __enter__(self) -> _FakeResponse:
            return self

        def __exit__(self, *exc: Any) -> None:
            return None

    def _fake_urlopen(req: Any, timeout: float) -> _FakeResponse:
        captured["body"] = req.data
        return _FakeResponse()

    monkeypatch.setattr("src.observability.wazuh.urllib_request.urlopen", _fake_urlopen)

    settings = SIEMSettings(transport="webhook", webhook_url="https://wazuh.example/integ")
    WazuhEmitter(settings).emit_scraper_broken(**_scraper_broken_kwargs())

    body = json.loads(captured["body"].decode("utf-8"))
    assert body["event"] == "scraper_broken"
    assert body["source"] == "google"
    assert body["last_failure_reason"] == "HTTP 503 from upstream"
    assert body["success_rate"] == 0.42


def test_scraper_broken_webhook_failure_is_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise(req: Any, timeout: float) -> Any:
        raise urllib_error.URLError("Wazuh manager unreachable")

    monkeypatch.setattr("src.observability.wazuh.urllib_request.urlopen", _raise)

    emitter = WazuhEmitter(SIEMSettings(transport="webhook", webhook_url="https://wazuh.example/integ"))
    emitter.emit_scraper_broken(**_scraper_broken_kwargs())  # must not raise
