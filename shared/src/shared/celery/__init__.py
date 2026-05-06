"""Celery primitives shared between backend and workers."""

from shared.celery.base_task import BaseScraperTask
from shared.celery.retry import MAX_RETRIES, RETRY_DELAYS, get_retry_delay

__all__ = ["MAX_RETRIES", "RETRY_DELAYS", "BaseScraperTask", "get_retry_delay"]
