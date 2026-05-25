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

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from database.models import AuditLog, User
from src.audit.hash_chain import CHAIN_START_SENTINEL, compute_row_hash, get_latest_row_hash, serialize_audit_row

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = structlog.get_logger(__name__)


def resolve_chain_anchor_prev_hash(db: Session, first_row: AuditLog) -> str:
    """``row_hash`` of the audit row immediately before ``first_row`` in global order.

    Used when verifying a filtered window: the first returned row may link to
    a predecessor outside the filter. If there is no predecessor, returns
    :data:`src.audit.hash_chain.CHAIN_START_SENTINEL` (same origin as
    :func:`verify_hash_chain` with default ``initial_prev_hash``).

    Semantics for ``actor`` (or any non-chronological filter): rows are still
    ordered by ``(created_at, id)`` ascending; the anchor is always the global
    predecessor of that first row, so intra-window ``prev_hash`` links remain
    consistent with the global chain.
    """
    pred = db.execute(
        select(AuditLog.row_hash)
        .where(
            (AuditLog.created_at < first_row.created_at)
            | ((AuditLog.created_at == first_row.created_at) & (AuditLog.id < first_row.id))
        )
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    return pred if pred is not None else CHAIN_START_SENTINEL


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

    Hash chain (#183): Each new audit row carries a prev_hash (the row_hash of
    the previous row or a CHAIN_START_SENTINEL) and a row_hash computed as
    SHA-256(prev_hash || canonical_json(row)). External auditors can verify
    integrity by walking the chain without trusting the DB trigger.
    """
    payload: dict[str, Any] = dict(details or {})
    payload["ip"] = ip
    payload["user_agent"] = user_agent

    if actor is None:
        actor = f"user:{user_id}" if user_id is not None else "anonymous"

    # Get the previous row's hash to seed the chain.
    latest_rows = (
        db.execute(select(AuditLog.row_hash).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(1))
        .scalars()
        .all()
    )
    prev_hash = get_latest_row_hash(latest_rows)

    created_at = datetime.now(UTC)

    # Build the row with hashes already populated so the INSERT satisfies
    # the NOT NULL constraint on the new columns.
    row = AuditLog(
        actor=actor,
        action=action,
        entity_type=target_table,
        entity_id=str(target_id) if target_id is not None else None,
        user_id=user_id,
        evidence_id=evidence_id,
        target_table=target_table,
        payload=payload,
        source_ip=ip,
        user_agent=user_agent,
        created_at=created_at,
        prev_hash=prev_hash,
        row_hash="",
    )
    row_data = serialize_audit_row(row)
    row.row_hash = compute_row_hash(prev_hash, row_data)

    db.add(row)
    db.flush()

    logger.info(
        "audit.recorded",
        action=action,
        actor=actor,
        target_table=target_table,
        target_id=target_id,
        evidence_id=evidence_id,
        row_hash=row.row_hash,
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


def list_audit_logs(
    db: Session,
    *,
    requester_role: str,
    requester_team_id: int | None = None,
    page: int = 1,
    page_size: int = 20,
    action: str | None = None,
    user_id: int | None = None,
    target_table: str | None = None,
    target_id: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Paginated audit-log read for the SUPERVISOR + ADMINISTRATOR viewer (#177).

    RBAC scope mirrors :func:`src.dossier.service.list_dossiers` (#163):

    - ``ADMINISTRATOR`` — sees every audit row.
    - ``SUPERVISOR`` — sees rows whose ``user_id`` belongs to a User with
      the requester's ``team_id``. SUPERVISOR with ``team_id=None``
      collapses to an empty visibility set (defensive default — same as
      the dossier rule). System-emitted rows (``user_id IS NULL``) are
      visible to ``ADMINISTRATOR`` only.
    - ``INVESTIGATOR`` — should never reach here (the router blocks
      with 403 + ``audit.access_denied`` row before the service is
      called); the service raises ``ValueError`` if a non-privileged
      role slips through, as a defensive belt-and-braces guard.

    Returns ``(items, total)`` shaped for :class:`AuditLogItemResponse`.
    """
    if page < 1 or page_size < 1 or page_size > 200:
        raise ValueError(f"invalid_pagination:page={page}, page_size={page_size}")

    if requester_role not in {"SUPERVISOR", "ADMINISTRATOR"}:
        # Belt-and-braces — the router gate is the primary check.
        raise ValueError(f"insufficient_role:{requester_role}")

    where_clauses: list[Any] = []

    if requester_role == "SUPERVISOR":
        if requester_team_id is None:
            # No team → no scope. Return zero rows rather than the world.
            where_clauses.append(AuditLog.id.is_(None))
        else:
            # Scope to actors on the same team. Aliased so SQLAlchemy
            # doesn't auto-correlate this User reference with the outer
            # query's JOIN to ``users`` (which would leave the EXISTS
            # subquery without a FROM clause and raise
            # ``InvalidRequestError``).
            user_scope = aliased(User)
            where_clauses.append(
                select(user_scope.id)
                .where(user_scope.id == AuditLog.user_id, user_scope.team_id == requester_team_id)
                .exists()
            )
    # ADMINISTRATOR — no scope clause.

    if action:
        where_clauses.append(AuditLog.action == action)
    if user_id is not None:
        where_clauses.append(AuditLog.user_id == user_id)
    if target_table:
        where_clauses.append(AuditLog.entity_type == target_table)
    if target_id is not None:
        where_clauses.append(AuditLog.entity_id == target_id)
    if date_from is not None:
        where_clauses.append(AuditLog.created_at >= date_from)
    if date_to is not None:
        where_clauses.append(AuditLog.created_at <= date_to)

    count_stmt = select(func.count(AuditLog.id)).where(*where_clauses)
    total = int(db.execute(count_stmt).scalar_one())

    page_stmt = (
        select(AuditLog, User.name)
        .join(User, User.id == AuditLog.user_id, isouter=True)
        .where(*where_clauses)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )

    rows = db.execute(page_stmt).all()

    items: list[dict[str, Any]] = [
        {
            "id": row.id,
            "created_at": row.created_at,
            "actor": row.actor,
            "action": row.action,
            "user_id": row.user_id,
            "user_name": user_name,
            "target_table": row.entity_type,
            "target_id": row.entity_id,
            "source_ip": row.source_ip or (row.payload or {}).get("ip"),
            "user_agent": row.user_agent or (row.payload or {}).get("user_agent"),
            "payload": row.payload or {},
            "row_hash": row.row_hash,
            "prev_hash": row.prev_hash,
        }
        for row, user_name in rows
    ]

    return items, total
