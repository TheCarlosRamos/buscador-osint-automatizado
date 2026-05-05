"""Investigation lifecycle service — issue #72.

Owns the create / read / update flow for ``Inquiry``, ``Search`` and
``SearchCriterion``. Mirrors the layout of :mod:`src.audit.service` and
:mod:`src.persons.service`:

- Module-level functions, sync ``Session``, ORM returns (no Pydantic).
- ``db.add()`` + ``db.flush()`` only — the caller's transaction wraps
  everything, so failures bubble up and the caller's ``rollback()`` cleans
  up partial state. Matches the pattern in
  ``backend/src/etl/etl_tasks.py`` (the only other multi-row writer).
- Side effects are recorded via :func:`src.audit.record_audit` so the
  LGPD-mandated trail catches every write.

Portuguese ↔ English mapping kept identical to the rest of the project:

    INQUERITO       -> inquiries           (model: :class:`database.models.Inquiry`)
    BUSCA           -> searches            (model: :class:`database.models.Search`)
    CRITERIO_BUSCA  -> search_criteria     (model: :class:`database.models.SearchCriterion`)

Function names retain the Portuguese form mandated by the issue spec so the
service surface matches what the API / Celery layers will call.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from database.models import Inquiry, Search, SearchCriterion, User
from src.audit import record_audit

logger = structlog.get_logger(__name__)


# Whitelisted keys accepted by ``create_inquerito`` from the free-form
# ``dados_inquerito`` dict. Keeping this explicit avoids a malicious caller
# setting columns the issue spec did not authorise (e.g. ``id``,
# ``created_at``).
_INQUIRY_WRITABLE_KEYS: tuple[str, ...] = (
    "code",
    "status",
    "minimization_profile",
    "responsible_agent_id",
)

# Allow-listed inquiry status transitions. Any value outside this set is a
# typo or a caller bug and is rejected at the service boundary so a typo'd
# state never reaches the audit trail.
_INQUIRY_STATUSES: frozenset[str] = frozenset({"open", "closed", "suspended"})

# Allow-listed criterion types. Mirrors the issue body
# (``cpf | email | phone | name | ...``); ``...`` is left open by design,
# so the list is permissive — only obviously-wrong shapes (empty / None)
# are rejected. The DB column is ``String(32)``, so length is enforced at
# the schema layer.
_REQUIRED_CRITERION_KEYS: tuple[str, ...] = ("criterion_type", "criterion_value")


class InvestigacaoError(ValueError):
    """Base for service-level domain errors. Inherits ``ValueError`` so existing
    callers with broad ``except ValueError`` blocks keep working."""


class UnknownInquiryError(InvestigacaoError):
    """Raised when ``id_inquerito`` does not match any row."""


class InvalidCriterionError(InvestigacaoError):
    """Raised when a criterion entry is missing required keys, has an empty
    value, or otherwise fails validation. The caller is expected to roll back
    the surrounding transaction so neither the ``Search`` nor any partial
    ``SearchCriterion`` row is left behind."""


def create_inquerito(db: Session, dados_inquerito: dict[str, Any]) -> Inquiry:
    """Persist a new inquiry. Only whitelisted keys from ``dados_inquerito``
    are applied; ``status`` defaults to ``"open"``.

    The audit row uses ``actor="system:investigacao"`` because the API layer
    has not yet wired the request-level :class:`RequestContext` — callers that
    have a user id should write a follow-up audit entry with the correct
    ``actor``.
    """
    payload = {k: dados_inquerito[k] for k in _INQUIRY_WRITABLE_KEYS if k in dados_inquerito}
    if "code" not in payload or not payload["code"]:
        raise InvestigacaoError("dados_inquerito['code'] is required")
    payload.setdefault("status", "open")

    inquiry = Inquiry(**payload)
    db.add(inquiry)
    db.flush()

    record_audit(
        db,
        actor="system:investigacao",
        action="inquiry.create",
        target_table="inquiries",
        target_id=inquiry.id,
        ip=None,
        user_agent=None,
        details={"code": inquiry.code, "status": inquiry.status},
    )
    return inquiry


def create_busca(
    db: Session,
    id_usuario: int,
    id_inquerito: int,
    criterios: list[dict[str, Any]],
) -> Search:
    """Persist a new search atomically with its structured criteria.

    Validates that ``id_inquerito`` references an existing row before any
    insert — otherwise the caller could leave dangling ``SearchCriterion``
    rows pointing at a search that never lands. Each entry in ``criterios``
    must contain ``criterion_type`` and a non-empty ``criterion_value``;
    invalid entries raise :class:`InvalidCriterionError` and the caller's
    transaction rollback drops the in-flight :class:`Search`.
    """
    if id_inquerito is None:
        raise UnknownInquiryError("id_inquerito is required — searches must be linked to an inquiry")

    inquiry = db.get(Inquiry, id_inquerito)
    if inquiry is None:
        raise UnknownInquiryError(f"inquiry id={id_inquerito} not found")

    # Synthesised legacy ``query`` field for back-compat with consumers that
    # still read ``Search.query``. The structured rows in ``search_criteria``
    # are the canonical source going forward.
    legacy_query = " | ".join(f"{c.get('criterion_type', '?')}={c.get('criterion_value', '')}" for c in criterios)

    search = Search(
        inquiry_id=id_inquerito,
        query=legacy_query,
        created_by=id_usuario,
    )
    db.add(search)
    db.flush()  # populate search.id for FK linkage below

    for index, raw in enumerate(criterios):
        for key in _REQUIRED_CRITERION_KEYS:
            if key not in raw:
                raise InvalidCriterionError(f"criterios[{index}] missing required key '{key}'")
        criterion_type = raw["criterion_type"]
        criterion_value = raw["criterion_value"]
        if not criterion_type or not criterion_value:
            raise InvalidCriterionError(f"criterios[{index}] has empty type or value")
        db.add(
            SearchCriterion(
                search_id=search.id,
                criterion_type=criterion_type,
                criterion_value=criterion_value,
            )
        )

    db.flush()

    record_audit(
        db,
        action="search.create",
        target_table="searches",
        target_id=search.id,
        user_id=id_usuario,
        ip=None,
        user_agent=None,
        details={"inquiry_id": id_inquerito, "criteria_count": len(criterios)},
    )
    return search


def get_inquerito_por_id(db: Session, id_inquerito: int) -> Inquiry | None:
    """Read an inquiry with its searches eagerly loaded. ``selectinload`` is
    chosen over ``joinedload`` because an inquiry typically has many searches
    — a separate ``IN (?, ?, ...)`` query keeps the payload lean."""
    stmt = select(Inquiry).options(selectinload(Inquiry.searches)).where(Inquiry.id == id_inquerito)
    return db.execute(stmt).scalar_one_or_none()


def get_busca_por_id(db: Session, id_busca: int) -> Search | None:
    """Read a search with its criteria eagerly loaded via ``joinedload`` —
    typically only a handful of criteria per search, so a single JOIN is the
    cheapest plan."""
    stmt = select(Search).options(joinedload(Search.criteria)).where(Search.id == id_busca)
    return db.execute(stmt).unique().scalar_one_or_none()


def get_buscas_por_usuario(db: Session, id_usuario: int) -> list[Search]:
    """Every search created by ``id_usuario``, newest first."""
    stmt = select(Search).where(Search.created_by == id_usuario).order_by(Search.created_at.desc())
    return list(db.execute(stmt).scalars())


def list_inqueritos_por_agente(db: Session, id_agente: int) -> list[Inquiry]:
    """Every inquiry assigned to ``id_agente``."""
    stmt = select(Inquiry).where(Inquiry.responsible_agent_id == id_agente)
    return list(db.execute(stmt).scalars())


def list_inqueritos(
    db: Session,
    *,
    requester_id: int,
    requester_role: str,
    requester_team_id: int | None = None,
    page: int = 1,
    page_size: int = 20,
    sort_direction: str = "desc",
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    code: str | None = None,
    status_filter: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Paginated, RBAC-filtered inquiry list (#216).

    RBAC scope mirrors :func:`src.orchestration.service.list_searches`
    rather than ``list_inqueritos_por_agente`` — the latter filters on
    ``Inquiry.responsible_agent_id`` which the implicit-create path
    (#214) never sets, so an investigator would see zero of their
    inquiries. Instead we scope through ``Search.created_by``:

    - ``INVESTIGATOR`` — inquiries linked to any Search they created.
    - ``SUPERVISOR`` — same plus inquiries whose linked Search creators
      share the requester's ``team_id``. ``team_id=None`` falls back to
      own-only (defensive default — a misconfigured supervisor account
      never accidentally exposes other agents' work).
    - ``ADMINISTRATOR`` — all inquiries.

    Returns ``(items, total)``. Each item is a dict shaped for
    :class:`InquiryListItemResponse`. ``linked_search_count`` is filled
    via a per-row sub-query — same N+1 trade-off ``list_searches``
    accepts for ``search_terms`` over a bounded page (≤200).
    """
    if page < 1 or page_size < 1 or page_size > 200:
        raise ValueError(f"invalid_pagination:page={page}, page_size={page_size}")

    where_clauses: list[Any] = []

    # RBAC scope. The subquery returns the inquiry ids the requester is
    # allowed to see; the outer WHERE clause applies it via ``IN``.
    if requester_role == "INVESTIGATOR":
        scope_subq = select(Search.inquiry_id).where(Search.created_by == requester_id)
        where_clauses.append(Inquiry.id.in_(scope_subq))
    elif requester_role == "SUPERVISOR":
        if requester_team_id is None:
            scope_subq = select(Search.inquiry_id).where(Search.created_by == requester_id)
            where_clauses.append(Inquiry.id.in_(scope_subq))
        else:
            scope_subq = (
                select(Search.inquiry_id)
                .join(User, User.id == Search.created_by, isouter=True)
                .where(or_(User.team_id == requester_team_id, Search.created_by == requester_id))
            )
            where_clauses.append(Inquiry.id.in_(scope_subq))
    # ADMINISTRATOR — no scope clause.

    if date_from is not None:
        where_clauses.append(Inquiry.created_at >= date_from)
    if date_to is not None:
        where_clauses.append(Inquiry.created_at <= date_to)
    if code:
        where_clauses.append(Inquiry.code.ilike(f"%{code}%"))
    if status_filter:
        where_clauses.append(Inquiry.status == status_filter)

    count_stmt = select(func.count(Inquiry.id)).select_from(Inquiry).where(*where_clauses)
    total = int(db.execute(count_stmt).scalar_one())

    order = Inquiry.created_at.asc() if sort_direction == "asc" else Inquiry.created_at.desc()
    page_stmt = (
        select(Inquiry, User.name)
        .join(User, User.id == Inquiry.responsible_agent_id, isouter=True)
        .where(*where_clauses)
        .order_by(order, Inquiry.id.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )

    rows = db.execute(page_stmt).all()

    items: list[dict[str, Any]] = []
    for inquiry, agent_name in rows:
        # Per-row count of linked searches. Bounded page keeps this
        # cheap; if the page size grows we can swap for a single
        # GROUP BY in the page query.
        linked_count = int(
            db.execute(select(func.count(Search.id)).where(Search.inquiry_id == inquiry.id)).scalar_one()
        )
        items.append(
            {
                "id": inquiry.id,
                "code": inquiry.code,
                "status": inquiry.status,
                "created_at": inquiry.created_at,
                "responsible_agent_name": agent_name,
                "deadline": inquiry.deadline,
                "classification": inquiry.classification,
                "linked_search_count": linked_count,
            }
        )

    return items, total


def update_inquerito_status(db: Session, id_inquerito: int, novo_status: str) -> Inquiry:
    """Transition an inquiry's status. Validates against the allow-list so a
    typo can't leave the inquiry in a state the rest of the system doesn't
    understand."""
    if novo_status not in _INQUIRY_STATUSES:
        raise InvestigacaoError(f"novo_status={novo_status!r} not in {sorted(_INQUIRY_STATUSES)}")

    inquiry = db.get(Inquiry, id_inquerito)
    if inquiry is None:
        raise UnknownInquiryError(f"inquiry id={id_inquerito} not found")

    previous_status = inquiry.status
    inquiry.status = novo_status
    db.flush()

    record_audit(
        db,
        actor="system:investigacao",
        action="inquiry.update_status",
        target_table="inquiries",
        target_id=inquiry.id,
        ip=None,
        user_agent=None,
        details={"from": previous_status, "to": novo_status},
    )
    return inquiry
