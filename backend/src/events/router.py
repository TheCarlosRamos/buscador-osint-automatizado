"""FastAPI events endpoint — issue #18 §3.

Currently exposes:

- ``GET /api/events/stream?search_id={id}`` — Server-Sent Events stream
  forwarding every Kafka event for the given search to the connected
  client. Auto-reconnects natively in the browser via ``EventSource``.

The polling fallback (``GET /api/searches/{id}/status``) was originally
served from this module in PR 1 of #18; PR 4 of #21 moved it to
:mod:`src.orchestration.router` so the response could include the
per-worker breakdown that the orchestrator owns.

The SSE endpoint shares its RBAC with the orchestration status path:
the caller must own the search (``search.created_by == current_user.id``)
or be a SUPERVISOR / ADMINISTRATOR. Anything else is a 403 — we don't
leak information about searches the user can't see.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from database.models import Search, User
from src.auth.dependencies import get_current_user, get_db

router = APIRouter(tags=["events"])


_PRIVILEGED_ROLES: frozenset[str] = frozenset({"SUPERVISOR", "ADMINISTRATOR"})

# Heartbeat cadence for the SSE stream. Browsers / proxies will close
# idle HTTP connections at ~30-60s; sending a comment line every 15s
# keeps the connection warm without forcing the client to reconnect.
_SSE_HEARTBEAT_SECONDS: float = 15.0


def _resolve_search_or_403(
    db: Session,
    search_id: int,
    user: User,
) -> Search:
    """Look up the search and apply the RBAC filter common to both endpoints.

    Raises 404 for unknown ids and 403 when the caller doesn't own the
    search and isn't a supervisor / administrator. Returning the same
    "not authorised" code regardless of "missing" vs "not yours" would
    leak the existence of the search.
    """
    search = db.get(Search, search_id)
    if search is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="search_not_found")

    user_role = user.role.value if hasattr(user.role, "value") else user.role
    if search.created_by != user.id and user_role not in _PRIVILEGED_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")
    return search


@router.get("/api/events/stream")
async def stream_events(
    request: Request,
    search_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> EventSourceResponse:
    """Stream Kafka events for ``search_id`` via SSE.

    The endpoint does NOT replay history — only events that arrive after
    the connection is opened are forwarded. Clients that need backfill
    should hit the status endpoint first, then open the stream.
    """
    _resolve_search_or_403(db, search_id, user)

    consumer = getattr(request.app.state, "kafka_consumer", None)
    if consumer is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="event_stream_unavailable",
        )

    queue = consumer.subscribe(str(search_id))

    async def _generator() -> AsyncIterator[dict[str, Any]]:
        try:
            while True:
                if await request.is_disconnected():
                    return
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=_SSE_HEARTBEAT_SECONDS)
                except TimeoutError:
                    # Heartbeat keeps proxies / browsers from closing
                    # the connection during quiet periods. SSE comment
                    # lines (``: <text>``) are ignored by the client.
                    yield {"event": "ping", "data": ""}
                    continue
                yield {
                    "event": payload.get("event_type", "message"),
                    "data": json.dumps(payload, default=str),
                }
        finally:
            consumer.unsubscribe(str(search_id), queue)

    return EventSourceResponse(_generator())
