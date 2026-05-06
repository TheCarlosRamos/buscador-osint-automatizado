"""Compat shim — moved to ``shared.celery.retry`` (issues #23, #24).

Existing imports ``from src.queue.retry import MAX_RETRIES, ...`` continue
to resolve via this re-export. New code should import from
``shared.celery.retry`` directly.
"""

from shared.celery.retry import MAX_RETRIES, RETRY_DELAYS, get_retry_delay

__all__ = ["MAX_RETRIES", "RETRY_DELAYS", "get_retry_delay"]
