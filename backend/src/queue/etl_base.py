"""Base Celery task for ETL stages.

Thinner sibling of BaseScraperTask: same retry/audit hooks, but no Vault
proxy resolution (ETL does not talk to the public internet).
"""

from __future__ import annotations

import time
from typing import Any

import structlog
from celery import Task

from src.queue.retry import MAX_RETRIES, get_retry_delay

logger = structlog.get_logger(__name__)


class BaseETLTask(Task):
    abstract = True
    max_retries = MAX_RETRIES
    acks_late = True

    _start_time: float | None = None

    def before_start(self, task_id: str, args: tuple, kwargs: dict) -> None:
        self._start_time = time.monotonic()
        logger.info("etl_task_started", task_name=self.name, task_id=task_id)

    def after_return(
        self, status: str, retval: Any, task_id: str, args: tuple, kwargs: dict, einfo: Any
    ) -> None:
        elapsed = time.monotonic() - self._start_time if self._start_time else 0.0
        logger.info(
            "etl_task_completed",
            task_name=self.name,
            task_id=task_id,
            status=status,
            elapsed_seconds=round(elapsed, 3),
        )

    def on_retry(self, exc: Exception, task_id: str, args: tuple, kwargs: dict, einfo: Any) -> None:
        logger.warning(
            "etl_task_retry",
            task_name=self.name,
            task_id=task_id,
            retry_count=self.request.retries,
            exception=str(exc),
        )

    def on_failure(self, exc: Exception, task_id: str, args: tuple, kwargs: dict, einfo: Any) -> None:
        logger.error(
            "etl_task_failed",
            task_name=self.name,
            task_id=task_id,
            exception=str(exc),
            retries_exhausted=self.request.retries >= self.max_retries,
        )

    def retry_with_backoff(self, exc: Exception, **kwargs: Any) -> None:
        delay = get_retry_delay(self.request.retries)
        self.retry(exc=exc, countdown=delay, **kwargs)
