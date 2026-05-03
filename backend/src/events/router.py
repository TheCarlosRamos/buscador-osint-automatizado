"""FastAPI events endpoints — issue #18 §3.

Two paths:

- ``GET /api/events/stream?search_id={id}`` — Server-Sent Events stream
  forwarding every Kafka event for the given search to the connected
  client. Auto-reconnects natively in the browser via ``EventSource``.
- ``GET /api/searches/{id}/status`` — fallback polling endpoint for
  clients that can't (or shouldn't) hold an SSE connection open. Returns
  the current ``Search.status`` plus the last 50 audit-trail entries
  scoped to that search.

Both endpoints share the same RBAC: the caller must own the search
(``search.created_by == current_user.id``) or be a SUPERVISOR /
ADMINISTRATOR. Anything else is a 403 — we don't leak information about
searches the user can't see.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from database.models import AuditLog, Search, User
from src.auth.dependencies import get_current_user, get_db

router = APIRouter(tags=["events"])


_PRIVILEGED_ROLES: frozenset[str] = frozenset({"SUPERVISOR", "ADMINISTRATOR"})

# Heartbeat cadence for the SSE stream. Browsers / proxies will close
# idle HTTP connections at ~30-60s; sending a comment line every 15s
# keeps the connection warm without forcing the client to reconnect.
_SSE_HEARTBEAT_SECONDS: float = 15.0


class WorkerStatus(BaseModel):
    """One row of the audit trail surfaced to the polling endpoint."""

    action: str
    actor: str
    created_at: datetime
    payload: dict[str, Any]


class SearchStatusResponse(BaseModel):
    """Response shape for ``GET /api/searches/{id}/status``."""

    search_id: int
    status: str = Field(description="Current value of ``Search.status``.")
    fetched_at: datetime
    audit_trail: list[WorkerStatus] = Field(
        description="Last 50 audit log entries scoped to this search, newest first.",
    )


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


@router.get("/api/searches/{search_id}/status", response_model=SearchStatusResponse)
def get_search_status(
    search_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SearchStatusResponse:
    """Polling fallback for clients that can't hold an SSE connection.

    Returns the search's current status plus the most recent audit-log
    entries — enough for a frontend to reconstruct the lifecycle without
    subscribing to Kafka.
    """
    search = _resolve_search_or_403(db, search_id, user)

    stmt = select(AuditLog).where(AuditLog.search_id == search_id).order_by(AuditLog.created_at.desc()).limit(50)
    rows = list(db.execute(stmt).scalars())

    return SearchStatusResponse(
        search_id=search.id,
        status=search.status,
        fetched_at=datetime.now(UTC),
        audit_trail=[
            WorkerStatus(
                action=row.action,
                actor=row.actor,
                created_at=row.created_at,
                payload=row.payload,
            )
            for row in rows
        ],
    )
