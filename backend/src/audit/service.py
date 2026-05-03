"""Append-only audit trail service (issue #75).

Sits on top of the ``audit_logs`` table that #26-B / #103 made immutable
(``BEFORE UPDATE OR DELETE`` trigger raises ``insufficient_privilege``) and
#26-C / #104 partitioned by month. The service deliberately exposes **only**
insert + read — there is no ``update_*`` or ``delete_*`` here, matching the
issue's restrição arquitetural.

English ↔ Portuguese mapping (issue #75 uses Portuguese parameter names; the
codebase convention is English with the mapping spelled out here):

    Issue parameter    -> service parameter   -> column / payload location
    --------------------------------------------------------------------
    id_usuario         -> user_id             -> ``actor`` (formatted ``"user:{id}"``)
    acao               -> action              -> ``action``
    tabela_alvo        -> target_table        -> ``entity_type``
    id_tabela_alvo     -> target_id           -> ``entity_id`` (stringified)
    ip_origem          -> ip                  -> ``payload["ip"]``
    user_agent         -> user_agent          -> ``payload["user_agent"]``
    id_evidencia       -> evidence_id         -> ``evidence_id`` (FK column added by #75 / migration 0009)
    detalhes           -> details             -> merged into ``payload`` (does not overwrite ``ip`` / ``user_agent``)

Actor resolution — :func:`record_audit` accepts both:

- ``user_id=42`` → ``actor="user:42"`` (the default for human-initiated actions)
- ``actor="system:etl"`` → used verbatim (for machine-initiated actions where
  there is no human user_id, e.g. ETL pipeline writes, bootstrap migrations)
- neither → ``actor="anonymous"`` (the login-with-unknown-email case)

When both ``actor`` and ``user_id`` are given, the explicit ``actor`` wins so
callers who mix system-action attribution with a triggering user can pick the
exact label they want.

The auth and ETL audit-write call sites have been migrated to this service
(#126 / closed). The repository helper ``repo.write_audit`` is gone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import select

from database.models import AuditLog

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = structlog.get_logger(__name__)


def record_audit(
    db: Session,
    *,
    action: str,
    target_table: str,
    ip: str | None,
    user_agent: str | None,
    actor: str | None = None,
    user_id: int | None = None,
    target_id: int | None = None,
    evidence_id: int | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Append a single immutable audit row and return it.

    Uses the **caller's** session so the audit record commits in the same
    transaction as the action it audits — if the surrounding work rolls back,
    the audit row rolls back with it (matching issue #75's acceptance bullet
    "código utiliza a Session atual"). The returned object is flushed but
    not committed.

    Actor resolution: ``actor`` if explicitly provided (e.g. ``"system:etl"``);
    else ``f"user:{user_id}"`` if ``user_id`` is provided; else
    ``"anonymous"``. Explicit ``actor`` always wins so callers who attribute a
    system action to a triggering user can still pick the canonical actor
    label.

    The ``details`` dict is merged into ``payload`` after ``ip`` and
    ``user_agent`` are written — keys named ``ip`` or ``user_agent`` inside
    ``details`` will be silently overridden by the explicit parameters so the
    network-of-record fields are never accidentally fudged by a caller's
    free-form metadata.
    """
    payload: dict[str, Any] = dict(details or {})
    payload["ip"] = ip
    payload["user_agent"] = user_agent

    if actor is None:
        actor = f"user:{user_id}" if user_id is not None else "anonymous"

    row = AuditLog(
        actor=actor,
        action=action,
        entity_type=target_table,
        entity_id=str(target_id) if target_id is not None else None,
        evidence_id=evidence_id,
        payload=payload,
    )
    db.add(row)
    db.flush()
    logger.info(
        "audit.recorded",
        action=action,
        actor=actor,
        target_table=target_table,
        target_id=target_id,
        evidence_id=evidence_id,
    )
    return row


def get_history_by_user(db: Session, user_id: int) -> list[AuditLog]:
    """Every audit row whose ``actor`` is ``user:{user_id}``, newest first.

    Use case: leak / misuse investigations — "what did this operator do?".
    """
    actor = f"user:{user_id}"
    return list(
        db.execute(
            select(AuditLog).where(AuditLog.actor == actor).order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        )
        .scalars()
        .all()
    )


def get_history_by_record(db: Session, target_table: str, target_id: int) -> list[AuditLog]:
    """Every audit row referencing ``(target_table, target_id)``, newest first.

    Use case: per-record history — "every modification or access to this row".
    """
    return list(
        db.execute(
            select(AuditLog)
            .where(AuditLog.entity_type == target_table, AuditLog.entity_id == str(target_id))
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        )
        .scalars()
        .all()
    )


def get_history_by_evidence(db: Session, evidence_id: int) -> list[AuditLog]:
    """Chain-of-custody view: every audit row linked to one evidence, newest first.

    Use case: "who downloaded / viewed this specific evidence and when?".
    Backed by the indexed ``evidence_id`` FK column added in migration 0009.
    """
    return list(
        db.execute(
            select(AuditLog)
            .where(AuditLog.evidence_id == evidence_id)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        )
        .scalars()
        .all()
    )
