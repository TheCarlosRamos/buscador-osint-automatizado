"""Compat shim — moved to ``shared.celery.base_task`` (issues #23, #24).

Existing imports ``from src.queue.base_task import BaseScraperTask, ...``
continue to resolve via this re-export. New code should import from
``shared.celery.base_task`` directly.

The two underscore-prefixed helpers (``_record_task_audit``,
``_dispatch_evidence_pipeline``) are re-exported because
``backend/tests/unit/test_base_task_audit.py`` imports them by name and
``import *`` skips underscore-prefixed names.
"""

from shared.celery.base_task import (
    BaseScraperTask,
    _dispatch_evidence_pipeline,
    _record_task_audit,
)

__all__ = ["BaseScraperTask", "_dispatch_evidence_pipeline", "_record_task_audit"]
