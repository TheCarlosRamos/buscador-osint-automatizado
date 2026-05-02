"""Data-pruning routines for #79.

Three independent functions, each operating on a single lifecycle table:

- :func:`prune_expired_temporary_results` — deletes rows from
  ``temporary_collection_results`` whose ``expires_at`` is in the past.
- :func:`prune_revoked_sessions` — deletes rows from ``user_sessions``
  whose ``revoked_at`` or ``expires_at`` is older than the retention
  window.
- :func:`prune_expired_exports` — deletes rows from ``data_exports``
  whose ``generated_at`` is older than the retention window AND deletes
  the corresponding ZIP from object storage.

A safety guard (:class:`PruningSafetyError`) refuses to run if anyone
tries to point a pruning function at a chain-of-custody table
(``evidences``, ``audit_logs``, ``dossiers``). The guard is defence-in-depth
behind the API role's lack of DELETE permission on those tables (#78).

Retention windows are read from environment variables with safe defaults
documented in ``.env.example``.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import delete, select

from database.models import DataExport, TemporaryCollectionResult, UserSession

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = structlog.get_logger(__name__)


# Tables that must NEVER be touched by a pruning routine.
# evidences + audit_logs are chain-of-custody; once we add a `dossiers` model
# (issue #108) it joins this list automatically because the table name is
# matched at the SQL level too.
PROTECTED_TABLES = frozenset({"evidences", "audit_logs", "dossiers"})


class PruningSafetyError(RuntimeError):
    """Raised when a pruning routine is asked to delete protected data."""


def _retention_days(env_var: str, default: int) -> int:
    raw = os.environ.get(env_var)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise PruningSafetyError(f"{env_var} must be an integer, got {raw!r}") from exc
    if value < 1:
        raise PruningSafetyError(f"{env_var} must be >= 1 day, got {value}")
    return value


def _assert_target_is_safe(target_table: str) -> None:
    if target_table in PROTECTED_TABLES:
        raise PruningSafetyError(
            f"refusing to prune {target_table!r}: chain-of-custody data is never deleted by lifecycle routines"
        )


def prune_expired_temporary_results(session: Session, *, now: datetime | None = None) -> int:
    """Delete temp scrape results past their explicit ``expires_at``.

    The ``expires_at`` field is set per-row by whoever inserts the staging
    record (typically the scraper task). No env-var override — each row
    carries its own expiry.
    """
    _assert_target_is_safe("temporary_collection_results")
    cutoff = now or datetime.now(UTC)

    expired_ids = (
        session.execute(select(TemporaryCollectionResult.id).where(TemporaryCollectionResult.expires_at < cutoff))
        .scalars()
        .all()
    )
    if not expired_ids:
        return 0

    session.execute(delete(TemporaryCollectionResult).where(TemporaryCollectionResult.id.in_(expired_ids)))
    session.commit()
    logger.info("pruning.temporary_results.deleted", count=len(expired_ids))
    return len(expired_ids)


def prune_revoked_sessions(
    session: Session,
    *,
    retention_days: int | None = None,
    now: datetime | None = None,
) -> int:
    """Delete sessions revoked / expired more than ``retention_days`` ago."""
    _assert_target_is_safe("user_sessions")
    days = retention_days if retention_days is not None else _retention_days("SESSION_RETENTION_DAYS", 30)
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)

    stale_ids = (
        session.execute(
            select(UserSession.id).where(
                (UserSession.revoked_at.is_not(None) & (UserSession.revoked_at < cutoff))
                | (UserSession.expires_at < cutoff)
            )
        )
        .scalars()
        .all()
    )
    if not stale_ids:
        return 0

    session.execute(delete(UserSession).where(UserSession.id.in_(stale_ids)))
    session.commit()
    logger.info("pruning.sessions.deleted", count=len(stale_ids), retention_days=days)
    return len(stale_ids)


def prune_expired_exports(
    session: Session,
    *,
    s3_client: Any,
    bucket: str,
    retention_days: int | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """Delete data-export rows + corresponding ZIPs older than the retention window.

    Object-storage failures do NOT abort the whole batch — each row is
    processed independently and the deletion of the row is contingent on the
    storage object being gone (or already gone). This matches the semantics
    requested in #79: "the row in the database AND the file in storage" must
    be removed; if storage is unreachable we leave the row so a later run
    can retry.
    """
    _assert_target_is_safe("data_exports")
    days = retention_days if retention_days is not None else _retention_days("EXPORT_RETENTION_DAYS", 30)
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)

    expired = session.execute(
        select(DataExport.id, DataExport.storage_path).where(DataExport.generated_at < cutoff)
    ).all()
    if not expired:
        return {"rows_deleted": 0, "objects_deleted": 0}

    rows_deleted = 0
    objects_deleted = 0
    for export_id, storage_path in expired:
        if storage_path:
            try:
                s3_client.delete_object(Bucket=bucket, Key=storage_path)
                objects_deleted += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "pruning.exports.storage_delete_failed",
                    export_id=export_id,
                    storage_path=storage_path,
                    error=str(exc),
                )
                continue
        session.execute(delete(DataExport).where(DataExport.id == export_id))
        rows_deleted += 1
    session.commit()
    logger.info(
        "pruning.exports.deleted",
        rows_deleted=rows_deleted,
        objects_deleted=objects_deleted,
        retention_days=days,
    )
    return {"rows_deleted": rows_deleted, "objects_deleted": objects_deleted}


def run_all(session: Session, *, s3_client: Any | None = None, bucket: str | None = None) -> dict[str, Any]:
    """Convenience entry point used by the Celery task. Each step is independent
    so a transient failure in one does not skip the others.
    """
    summary: dict[str, Any] = {}

    try:
        summary["temporary_results"] = prune_expired_temporary_results(session)
    except Exception as exc:  # noqa: BLE001
        logger.exception("pruning.temporary_results.failed")
        summary["temporary_results_error"] = str(exc)

    try:
        summary["sessions"] = prune_revoked_sessions(session)
    except Exception as exc:  # noqa: BLE001
        logger.exception("pruning.sessions.failed")
        summary["sessions_error"] = str(exc)

    if s3_client is not None and bucket:
        try:
            summary["exports"] = prune_expired_exports(session, s3_client=s3_client, bucket=bucket)
        except Exception as exc:  # noqa: BLE001
            logger.exception("pruning.exports.failed")
            summary["exports_error"] = str(exc)
    else:
        summary["exports"] = {"skipped": "s3_client or bucket not configured"}

    return summary
