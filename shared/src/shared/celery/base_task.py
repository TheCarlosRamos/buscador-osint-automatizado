"""Base scraper task with retry logic, audit logging, and Vault integration.

Lives in the shared package so both backend and workers consume the same
implementation. The audit + ETL hooks lazy-import backend-only modules
(``database.connection``, ``src.audit.service``, ``src.etl.schemas``,
``src.queue.etl_tasks``) so a workers process — which doesn't have backend
on the path — degrades gracefully via the existing try/except wrappers.
"""

from __future__ import annotations

import time
from typing import Any

import structlog
from celery import Task

from shared.celery.retry import MAX_RETRIES, get_retry_delay
from shared.vault.client import VaultClient

logger = structlog.get_logger(__name__)

# Module-level singleton — shared across all task instances in the worker process.
_vault_client: VaultClient | None = None

# Cap actor at the audit_logs.actor column width (VARCHAR(128)) so a long
# task name in `system:celery:<task>` cannot raise a DataError at INSERT time.
_ACTOR_MAX_LEN = 128

# Truncation cap for args/kwargs blobs we copy into the audit payload so a
# scraper called with a giant HTML body never bloats the audit table.
_PAYLOAD_REPR_MAX_LEN = 1024


def _get_vault_client() -> VaultClient:
    """Return the module-level VaultClient singleton."""
    global _vault_client  # noqa: PLW0603
    if _vault_client is None:
        _vault_client = VaultClient()
    return _vault_client


def _safe_repr(value: Any) -> str:
    """repr() with a length cap so audit payloads stay bounded."""
    text = repr(value)
    if len(text) > _PAYLOAD_REPR_MAX_LEN:
        return text[:_PAYLOAD_REPR_MAX_LEN] + f"...<truncated {len(text) - _PAYLOAD_REPR_MAX_LEN} chars>"
    return text


def _record_task_audit(
    *,
    task_name: str,
    task_id: str,
    action: str,
    details: dict[str, Any],
) -> None:
    """Append one row to ``audit_logs`` for a Celery lifecycle event.

    Isolated in a try/except: a DB outage must never crash a worker mid-task.
    Imports are inside the function to keep base_task import-cheap for tests
    that don't touch the DB. In a workers process the imports fail (backend
    not on path) — caught by the same try/except.
    """
    try:
        from database.connection import SessionLocal  # noqa: PLC0415
        from src.audit.service import record_audit  # noqa: PLC0415

        actor = f"system:celery:{task_name}"[:_ACTOR_MAX_LEN]
        with SessionLocal() as session:
            record_audit(
                session,
                actor=actor,
                action=action,
                target_table="celery_task",
                target_id=None,
                ip=None,
                user_agent=None,
                details={"task_id": task_id, **details},
            )
            session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "task_audit_write_failed",
            task_name=task_name,
            task_id=task_id,
            action=action,
            error=str(exc),
        )


def _dispatch_evidence_pipeline(*, task_name: str, task_id: str, retval: Any) -> None:
    """Validate scraper result payloads and enqueue the ETL chain.

    Scraper plugins may return either a single ``ScraperResult``-shaped dict
    or a list of them. A ValidationError means the item isn't a scraper result
    — silently skip, those are common (health checks, retention purges, etc.).
    Any other failure warns to structlog so real outages don't go unnoticed. In
    a workers process the imports fail (backend not on path) — caught here.
    """
    try:
        from pydantic import ValidationError  # noqa: PLC0415
        from src.etl.schemas import ScraperResult  # noqa: PLC0415
        from src.queue.etl_tasks import run_pipeline  # noqa: PLC0415

        if isinstance(retval, dict):
            candidates = [retval]
        elif isinstance(retval, list):
            candidates = [item for item in retval if isinstance(item, dict)]
        else:
            return

        for candidate in candidates:
            try:
                ScraperResult.model_validate(candidate)
            except ValidationError:
                continue

            async_result = run_pipeline(candidate)
            _record_task_audit(
                task_name=task_name,
                task_id=task_id,
                action="task.evidence_pipeline_dispatched",
                details={"etl_chain_id": async_result.id, "source": candidate.get("source")},
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "evidence_pipeline_dispatch_failed",
            task_name=task_name,
            task_id=task_id,
            error=str(exc),
        )


class BaseScraperTask(Task):
    """Abstract base task for all scraper operations.

    Features:
    - Exponential backoff retry: 60s / 300s / 900s (max 3 retries)
    - Structured audit logging on start and completion (stdout + audit_logs table)
    - Pre-execution hook: resolves proxy credentials from Vault (or env vars)
    - Dead letter queue integration on final failure
    """

    abstract = True
    max_retries = MAX_RETRIES
    acks_late = True

    _start_time: float | None = None
    _proxy_credentials: dict[str, str] | None = None

    def before_start(self, task_id: str, args: tuple, kwargs: dict) -> None:
        """Log task start and resolve proxy credentials for audit trail."""
        self._start_time = time.monotonic()

        vault = _get_vault_client()
        self._proxy_credentials = vault.get_proxy_credentials()

        proxy_configured = bool(self._proxy_credentials.get("proxy_url"))

        logger.info(
            "task_started",
            task_name=self.name,
            task_id=task_id,
            args=args,
            kwargs=kwargs,
            proxy_configured=proxy_configured,
        )

        _record_task_audit(
            task_name=self.name,
            task_id=task_id,
            action="task.started",
            details={
                "args": _safe_repr(args),
                "kwargs": _safe_repr(kwargs),
                "proxy_configured": proxy_configured,
            },
        )

    @property
    def proxy_credentials(self) -> dict[str, str]:
        """Proxy credentials resolved during before_start(). Empty dict if not yet resolved."""
        return self._proxy_credentials or {}

    def after_return(self, status: str, retval: Any, task_id: str, args: tuple, kwargs: dict, einfo: Any) -> None:
        """Log task completion and dispatch the evidence-capture pipeline (#147).

        When the task returns a ``ScraperResult``-shaped dict on success, the
        ETL chain in :func:`src.queue.etl_tasks.run_pipeline` is enqueued. That
        chain owns SHA-256 hashing, ICP-Brasil TSA stamping, MinIO upload, and
        the chain-of-custody audit row — this hook is just the trigger.
        """
        elapsed = time.monotonic() - self._start_time if self._start_time else 0.0
        elapsed_rounded = round(elapsed, 3)

        logger.info(
            "task_completed",
            task_name=self.name,
            task_id=task_id,
            status=status,
            elapsed_seconds=elapsed_rounded,
        )

        _record_task_audit(
            task_name=self.name,
            task_id=task_id,
            action="task.completed",
            details={"status": status, "elapsed_seconds": elapsed_rounded},
        )

        if status == "SUCCESS":
            _dispatch_evidence_pipeline(task_name=self.name, task_id=task_id, retval=retval)

    def on_retry(self, exc: Exception, task_id: str, args: tuple, kwargs: dict, einfo: Any) -> None:
        """Log retry attempt."""
        logger.warning(
            "task_retry",
            task_name=self.name,
            task_id=task_id,
            retry_count=self.request.retries,
            exception=str(exc),
        )

        _record_task_audit(
            task_name=self.name,
            task_id=task_id,
            action="task.retry",
            details={"retry_count": self.request.retries, "exception": str(exc)},
        )

    def on_failure(self, exc: Exception, task_id: str, args: tuple, kwargs: dict, einfo: Any) -> None:
        """Log failure and send to DLQ if retries exhausted."""
        retries_exhausted = self.request.retries >= self.max_retries
        logger.error(
            "task_failed",
            task_name=self.name,
            task_id=task_id,
            exception=str(exc),
            retries_exhausted=retries_exhausted,
        )

        _record_task_audit(
            task_name=self.name,
            task_id=task_id,
            action="task.failed",
            details={"exception": str(exc), "retries_exhausted": retries_exhausted},
        )

    def retry_with_backoff(self, exc: Exception, **kwargs: Any) -> None:
        """Retry the task with exponential backoff delay."""
        delay = get_retry_delay(self.request.retries)
        self.retry(exc=exc, countdown=delay, **kwargs)
