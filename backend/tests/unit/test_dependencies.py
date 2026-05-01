"""Unit tests for the auth dependencies — IP / user-agent hardening (#71 follow-up)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.auth.dependencies import _USER_AGENT_MAX_LENGTH, get_request_context

pytestmark = pytest.mark.unit


@dataclass
class _StubClient:
    host: str | None


class _StubRequest:
    """Minimal Request-shaped stub: only the bits ``get_request_context`` reads."""

    def __init__(self, *, host: str | None, user_agent: str | None) -> None:
        self.client = _StubClient(host=host) if host is not None else None
        self.headers = {"user-agent": user_agent} if user_agent is not None else {}


def test_get_request_context_passes_through_valid_ipv4() -> None:
    ctx = get_request_context(_StubRequest(host="192.168.1.42", user_agent="pytest/1.0"))
    assert ctx.ip == "192.168.1.42"
    assert ctx.user_agent == "pytest/1.0"


def test_get_request_context_passes_through_valid_ipv6() -> None:
    ctx = get_request_context(_StubRequest(host="::1", user_agent="pytest/1.0"))
    assert ctx.ip == "::1"


def test_get_request_context_invalid_ip_becomes_none() -> None:
    ctx = get_request_context(_StubRequest(host="not-an-ip", user_agent="pytest/1.0"))
    # The audit row carries ip=null instead of failing the request — see
    # docstring on get_request_context for the rationale.
    assert ctx.ip is None
    assert ctx.user_agent == "pytest/1.0"


def test_get_request_context_truncates_long_user_agent() -> None:
    long_ua = "A" * 600
    ctx = get_request_context(_StubRequest(host="127.0.0.1", user_agent=long_ua))
    assert ctx.user_agent is not None
    assert len(ctx.user_agent) == _USER_AGENT_MAX_LENGTH
    assert ctx.user_agent == "A" * _USER_AGENT_MAX_LENGTH


def test_get_request_context_handles_missing_client() -> None:
    """When FastAPI can't resolve the client (rare), ip is None."""
    ctx = get_request_context(_StubRequest(host=None, user_agent="pytest/1.0"))
    assert ctx.ip is None


def test_get_request_context_handles_missing_user_agent() -> None:
    ctx = get_request_context(_StubRequest(host="127.0.0.1", user_agent=None))
    assert ctx.user_agent is None
