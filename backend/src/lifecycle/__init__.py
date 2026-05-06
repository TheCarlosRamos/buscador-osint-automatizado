"""LGPD-compliant data lifecycle module (issue #79).

Owns the rules for what gets deleted, when, and what is **never** deleted.
The pruning routines are exposed as Celery tasks (registered via
``src.queue.tasks.data_retention_purge``) and the lower-level functions
are unit-testable in isolation.
"""

from src.lifecycle.pruning import (
    PROTECTED_TABLES,
    PruningSafetyError,
    prune_expired_exports,
    prune_expired_temporary_results,
    prune_revoked_sessions,
    run_all,
)

__all__ = [
    "PROTECTED_TABLES",
    "PruningSafetyError",
    "prune_expired_exports",
    "prune_expired_temporary_results",
    "prune_revoked_sessions",
    "run_all",
]
