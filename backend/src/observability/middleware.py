"""ASGI middleware — issue #16.

Currently exposes :class:`RequestIdMiddleware` which:

- Reads an inbound ``X-Request-Id`` header (so a frontend / API gateway /
  test harness can propagate a correlation id through the stack) or
  generates a fresh UUID4 when absent.
- Stores the id on ``request.state.request_id`` so downstream code (route
  handlers, dependencies, repositories) can read it without re-parsing
  the header.
- Binds ``request_id`` into :mod:`structlog.contextvars` for the duration
  of the request so every log line emitted inside the request handler
  carries it without a manual ``logger.bind(...)`` call. Cleared in a
  ``finally`` block so a worker thread reused for the next request
  starts clean.
- Echoes the id back on the response via ``X-Request-Id`` so a caller can
  correlate their request with server-side logs.

The middleware is intentionally HTTP-only — WebSocket / lifespan scopes
pass through untouched. SSE responses (``EventSourceResponse``) work fine
because they're regular HTTP under the covers.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import structlog

_REQUEST_ID_HEADER = "X-Request-Id"


class RequestIdMiddleware:
    """Inject and propagate a per-request correlation id.

    The id is preserved verbatim when the client sends one, otherwise
    generated. Both ends (server log + response header) carry the same
    value so a 500-error report from a user can be cross-referenced
    against the audit trail without timing-window guesswork.
    """

    def __init__(self, app: Callable[..., Awaitable[None]]) -> None:
        self.app = app

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Callable[[], Awaitable[dict[str, Any]]],
        send: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        request_id = headers.get(_REQUEST_ID_HEADER.lower()) or str(uuid.uuid4())
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_request_id(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                response_headers = list(message.get("headers", []))
                response_headers.append((_REQUEST_ID_HEADER.encode("latin-1"), request_id.encode("latin-1")))
                message = {**message, "headers": response_headers}
            await send(message)

        # ``bind_contextvars`` is process-local but contextvar-scoped, so
        # the bind here is automatically isolated per asyncio task.
        structlog.contextvars.bind_contextvars(request_id=request_id)
        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            structlog.contextvars.clear_contextvars()
