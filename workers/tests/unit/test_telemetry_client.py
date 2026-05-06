"""Unit tests for the workers→backend telemetry client (issue #23)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest

from workers.shared.telemetry_client import ensure_source_registered, report_telemetry


@pytest.mark.unit
class TestReportTelemetry:
    def test_returns_true_on_2xx(self):
        with patch("httpx.post") as post:
            post.return_value = MagicMock(status_code=200, text="ok")
            assert report_telemetry(source_name="stub", success=True, latency_ms=12) is True

        post.assert_called_once()
        call = post.call_args
        assert call.args[0].endswith("/api/internal/sources/stub/telemetry")
        assert call.kwargs["json"] == {
            "success": True,
            "latency_ms": 12,
            "failure_reason": None,
        }

    def test_returns_false_on_non_2xx(self):
        with patch("httpx.post") as post:
            post.return_value = MagicMock(status_code=500, text="boom")
            assert report_telemetry(source_name="stub", success=False, latency_ms=999) is False

    def test_returns_false_on_request_error(self):
        with patch("httpx.post") as post:
            post.side_effect = httpx.ConnectError("backend unreachable")
            assert report_telemetry(source_name="stub", success=True, latency_ms=10) is False

    def test_negative_latency_clamped_to_zero(self):
        with patch("httpx.post") as post:
            post.return_value = MagicMock(status_code=200, text="ok")
            report_telemetry(source_name="stub", success=False, latency_ms=-5)
            assert post.call_args.kwargs["json"]["latency_ms"] == 0

    def test_includes_x_worker_key_header(self, monkeypatch):
        monkeypatch.setenv("WORKER_API_KEY", "secret-123")
        with patch("httpx.post") as post:
            post.return_value = MagicMock(status_code=200, text="ok")
            report_telemetry(source_name="stub", success=True, latency_ms=1)

        assert post.call_args.kwargs["headers"] == {"X-Worker-Key": "secret-123"}


@pytest.mark.unit
class TestEnsureSourceRegistered:
    def test_returns_true_on_201(self):
        with patch("httpx.post") as post:
            post.return_value = MagicMock(status_code=201, text='{"id":1}')
            assert ensure_source_registered(source_name="stub") is True

    def test_returns_true_on_200_existing(self):
        """200 indicates the row already existed — still a success."""
        with patch("httpx.post") as post:
            post.return_value = MagicMock(status_code=200, text='{"status":"exists"}')
            assert ensure_source_registered(source_name="stub") is True

    def test_returns_false_on_5xx(self):
        with patch("httpx.post") as post:
            post.return_value = MagicMock(status_code=503, text="down")
            assert ensure_source_registered(source_name="stub") is False

    def test_default_payload_uses_engine_type(self):
        """Issue #197 — the boot-time POST carries plugin metadata
        (``supports`` / ``requires_role`` / ``needs_browser`` /
        ``requires_residential_proxy``) so backend can populate the
        Source row without importing the workers' registry. Defaults
        match the conservative ``@scraper_plugin`` defaults."""
        with patch("httpx.post") as post:
            post.return_value = MagicMock(status_code=201, text="ok")
            ensure_source_registered(source_name="stub")

        assert post.call_args.kwargs["json"] == {
            "type": "engine",
            "priority": 0,
            "supports": [],
            "requires_role": "INVESTIGATOR",
            "needs_browser": False,
            "requires_residential_proxy": False,
        }

    def test_payload_carries_plugin_metadata(self):
        """When the caller passes plugin metadata (the production code
        path from ``workers.celery_app._bootstrap_plugins``), every
        field round-trips into the POST body verbatim."""
        with patch("httpx.post") as post:
            post.return_value = MagicMock(status_code=201, text="ok")
            ensure_source_registered(
                source_name="dodf",
                supports=["NAME", "CPF"],
                requires_role="SUPERVISOR",
                needs_browser=True,
                requires_residential_proxy=False,
            )

        assert post.call_args.kwargs["json"] == {
            "type": "engine",
            "priority": 0,
            "supports": ["NAME", "CPF"],
            "requires_role": "SUPERVISOR",
            "needs_browser": True,
            "requires_residential_proxy": False,
        }
