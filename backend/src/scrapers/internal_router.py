"""Internal endpoints for the workers tier (issues #23, #24).

The workers run on ``scraper-net`` (no postgres route). To update the
``Source`` telemetry counters after each scrape attempt, they POST here.
Authentication is the shared ``X-Worker-Key`` header — a constant-time
compare against ``WORKER_API_KEY`` from Vault, falling back to the
``WORKER_API_KEY`` env var in dev.

Two endpoints:

- ``POST /api/internal/sources/{name}`` — idempotent upsert. Workers call
  this once per plugin on boot so a fresh deploy materialises ``Source``
  rows for every plugin without an Alembic seed.
- ``POST /api/internal/sources/{name}/telemetry`` — increments the
  source's running stats via :func:`src.source.service.update_telemetria_fonte`.
"""

from __future__ import annotations

import hmac
import json
import os
from typing import Annotated

import redis as redis_lib
import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.models import Source
from src.audit import record_audit
from src.auth.dependencies import get_db
from src.core.config import RedisSettings
from src.events import EventType, publish_event
from src.orchestration.service import maybe_mark_search_completed
from src.source.service import (
    SourceNotFoundError,
    update_telemetria_fonte,
)

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["internal"])

_DEFAULT_TYPE = "engine"
_VALID_TYPES = {"engine", "social", "registry", "api"}
# Mirrors ``ROLE_HIERARCHY`` from ``workers/shared/registry.py``.
# Duplicated here (one-time copy of a stable enum) so backend can
# validate the field without importing from workers/.
_VALID_ROLES = {"INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR"}


class TelemetryRequest(BaseModel):
    """Payload posted by ``BaseScraperTask.after_return`` after each scrape."""

    success: bool
    latency_ms: int = Field(ge=0)
    failure_reason: str | None = None


class SearchScraperStatusRequest(BaseModel):
    """Worker lifecycle payload for one scraper task within a search."""

    task_id: str = Field(min_length=1)
    status: str = Field(pattern="^(RUNNING|SUCCESS|FAILURE)$")
    result_count: int = Field(default=0, ge=0)
    error: str | None = None


class SourceUpsertRequest(BaseModel):
    """Payload posted at worker boot to register a plugin name.

    Plugin-registry metadata fields (``supports``, ``requires_role``,
    ``needs_browser``, ``requires_residential_proxy``) are #197's
    addition — they let the orchestration fan-out filter Source rows in
    pure SQL without importing ``workers.shared.registry``. All four
    are optional with conservative defaults so existing callers
    (pre-#197 worker images) keep working.
    """

    type: str = _DEFAULT_TYPE
    priority: int = 0
    supports: list[str] = Field(default_factory=list)
    requires_role: str = "INVESTIGATOR"
    needs_browser: bool = False
    requires_residential_proxy: bool = False


def _resolve_worker_api_key() -> str:
    """Resolve ``WORKER_API_KEY`` from Vault, falling back to the env var.

    Returns ``""`` when neither is configured — the auth check then refuses
    every request, which is the right fail-closed behaviour.
    """
    try:
        from shared.vault.client import VaultClient  # noqa: PLC0415

        vault = VaultClient()
        secrets = vault.read_secret("osint/worker_api_key")
        if secrets.get("key"):
            return str(secrets["key"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("worker_api_key_vault_read_failed", error=str(exc))
    return os.environ.get("WORKER_API_KEY", "")


def _require_worker_key(
    request: Request,
    x_worker_key: Annotated[str | None, Header(alias="X-Worker-Key")] = None,
) -> None:
    """Auth dependency — constant-time compare against the configured key.

    Logs a denial-audit row before raising so brute-force probes get
    captured. ``request.client.host`` is recorded for the source IP.
    """
    expected = _resolve_worker_api_key()
    presented = x_worker_key or ""

    if not expected or not hmac.compare_digest(expected, presented):
        ip = request.client.host if request.client else None
        ua = request.headers.get("user-agent")
        logger.warning("worker_internal_auth_failed", ip=ip, user_agent=ua)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_worker_key")


def _resolve_redis_client() -> redis_lib.Redis:
    settings = RedisSettings()
    return redis_lib.from_url(settings.url, decode_responses=True)


@router.post(
    "/api/internal/sources/{name}",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_worker_key)],
)
def upsert_source(
    name: str,
    payload: SourceUpsertRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, int | str]:
    """Idempotent registration: 201 on create, 200 on no-op."""
    if payload.type not in _VALID_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"invalid_type:{payload.type}",
        )
    if payload.requires_role not in _VALID_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"invalid_requires_role:{payload.requires_role}",
        )

    existing = db.query(Source).filter(Source.name == name).one_or_none()
    if existing is not None:
        # Refresh plugin metadata even when the row already exists so a
        # worker reboot can correct stale ``supports`` / ``requires_role``
        # / ``needs_browser`` / ``requires_residential_proxy`` values
        # after a plugin's class metadata changes (#197). Health
        # telemetry stays untouched — this endpoint only owns the
        # registration metadata.
        existing.type = payload.type
        existing.priority = payload.priority
        existing.supports = list(payload.supports)
        existing.requires_role = payload.requires_role
        existing.needs_browser = payload.needs_browser
        existing.requires_residential_proxy = payload.requires_residential_proxy
        record_audit(
            db,
            actor=f"system:worker:{name}",
            action="source.metadata_updated",
            target_table="sources",
            target_id=existing.id,
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
            details={
                "type": payload.type,
                "priority": payload.priority,
                "supports": list(payload.supports),
                "requires_role": payload.requires_role,
                "needs_browser": payload.needs_browser,
                "requires_residential_proxy": payload.requires_residential_proxy,
            },
        )
        db.commit()
        return {"id": existing.id, "name": existing.name, "status": "exists"}

    row = Source(
        name=name,
        type=payload.type,
        priority=payload.priority,
        is_active=True,
        health_status="UNKNOWN",
        supports=list(payload.supports),
        requires_role=payload.requires_role,
        needs_browser=payload.needs_browser,
        requires_residential_proxy=payload.requires_residential_proxy,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        # Race: another worker won the upsert between the check and the
        # insert. Re-resolve and return the existing row.
        db.rollback()
        existing = db.query(Source).filter(Source.name == name).one_or_none()
        if existing is None:
            raise
        return {"id": existing.id, "name": existing.name, "status": "exists"}

    record_audit(
        db,
        actor=f"system:worker:{name}",
        action="source.registered",
        target_table="sources",
        target_id=row.id,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        details={
            "type": payload.type,
            "priority": payload.priority,
            "supports": list(payload.supports),
            "requires_role": payload.requires_role,
            "needs_browser": payload.needs_browser,
            "requires_residential_proxy": payload.requires_residential_proxy,
        },
    )
    db.commit()
    return {"id": row.id, "name": row.name, "status": "created"}


@router.post(
    "/api/internal/sources/{name}/telemetry",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(_require_worker_key)],
)
def report_telemetry(
    name: str,
    payload: TelemetryRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, int | str | float | None]:
    """Update the source's running stats via the existing telemetry writer."""
    source = db.query(Source).filter(Source.name == name).one_or_none()
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"source_not_found:{name}",
        )

    try:
        updated = update_telemetria_fonte(
            db,
            id_fonte=source.id,
            sucesso=payload.success,
            tempo_ms=payload.latency_ms,
            motivo_falha=payload.failure_reason,
        )
    except SourceNotFoundError as exc:
        # Concurrent delete is unusual but handle it cleanly.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    record_audit(
        db,
        actor=f"system:worker:{name}",
        action="source.telemetry_reported",
        target_table="sources",
        target_id=source.id,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        details={
            "success": payload.success,
            "latency_ms": payload.latency_ms,
            "failure_reason": payload.failure_reason,
        },
    )
    db.commit()

    return {
        "id": updated.id,
        "name": updated.name,
        "health_status": updated.health_status,
        "success_rate": float(updated.success_rate) if updated.success_rate is not None else None,
        "total_attempts": updated.total_attempts,
    }


@router.post(
    "/api/internal/searches/{search_id}/scrapers/{name}/status",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(_require_worker_key)],
)
def report_search_scraper_status(
    search_id: int,
    name: str,
    payload: SearchScraperStatusRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, int | str | bool]:
    """Record per-search scraper progress for polling, SSE, and completion.

    Workers cannot write Postgres directly. This endpoint gives them a
    narrow authenticated channel to:

    - populate the Redis keys consumed by ``GET /api/searches/{id}/status``;
    - publish SCRAPER_* lifecycle events to SSE/Kafka;
    - let the backend mark a search ``completed`` once every dispatched
      scraper and its ETL work has settled.
    """
    redis_client = _resolve_redis_client()
    status_payload = {
        "status": payload.status,
        "result_count": payload.result_count,
        "error": payload.error,
        "task_id": payload.task_id,
    }
    redis_client.set(
        f"task:{search_id}:status:{name}",
        json.dumps(status_payload),
        ex=60 * 60 * 24,
    )
    redis_client.set(
        f"task:{search_id}:run:{payload.task_id}",
        json.dumps({"source": name, **status_payload}),
        ex=60 * 60 * 24,
    )

    event_type = {
        "RUNNING": EventType.SCRAPER_STARTED,
        "SUCCESS": EventType.SCRAPER_COMPLETED,
        "FAILURE": EventType.SCRAPER_FAILED,
    }[payload.status]
    event_details = {
        "scraper": name,
        "task_id": payload.task_id,
        "result_count": payload.result_count,
    }
    if payload.error:
        event_details["error"] = payload.error
    publish_event(
        getattr(request.app.state, "kafka_publisher", None),
        event_type=event_type,
        search_id=search_id,
        details=event_details,
    )

    record_audit(
        db,
        actor=f"system:worker:{name}",
        action="search.scraper_status_reported",
        target_table="searches",
        target_id=search_id,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        details=event_details | {"status": payload.status},
    )
    completed = False
    if payload.status in {"SUCCESS", "FAILURE"}:
        completed = maybe_mark_search_completed(
            db,
            search_id,
            redis_client=redis_client,
            publisher=getattr(request.app.state, "kafka_publisher", None),
        )
    db.commit()
    return {"search_id": search_id, "name": name, "status": payload.status, "completed": completed}
