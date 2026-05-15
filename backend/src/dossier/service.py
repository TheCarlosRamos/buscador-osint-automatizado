"""Dossier consolidation service — issue #74.

Owns the create / read flow for the ``dossiers`` table plus the aggregator
that hands the PDF generation engine (#17) every fact it needs to render a
report.

Pattern matches :mod:`src.audit.service`, :mod:`src.persons.service`,
:mod:`src.investigation.service`, and :mod:`src.collection.service`:
module-level functions, sync ``Session``, ORM returns, caller owns
``commit()``. Side effects are audit-logged.

Portuguese ↔ English mapping:

    DOSSIE -> dossiers (model :class:`database.models.Dossier`)

Function names retain the Portuguese form mandated by the issue spec.

Out of scope (#69 owns):
- ``Dossier.tsa_token`` is initialised to ``None``; the actual TSA call
  belongs to issue #69 wire-in. The slot is ready.

Out of scope (#108 / aggregator deviation):
- :func:`preparar_dados_para_relatorio` filters evidences by
  ``Evidence.read_only=True`` because the schema has no
  ``status="CONSOLIDADA"`` column today (#69 will add a
  ``verification_status`` column). The semantics match what #74 asks for —
  a locked, consolidation-ready evidence row — even though the column name
  is different.
"""

from __future__ import annotations

import base64
from datetime import datetime
from typing import Any

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload
from storage.services import fazer_upload_dossier

from database.models import (
    CollectionResult,
    Dossier,
    Evidence,
    Inquiry,
    Search,
    SearchCriterion,
    Source,
    User,
)
from src.audit import record_audit
from src.events import EventType, publish_event
from src.events.kafka import KafkaEventPublisher

logger = structlog.get_logger(__name__)


# Allow-listed dossier classifications. Mirrors the modelling document
# (PUBLIC | RESTRICTED | CONFIDENTIAL | SECRET) plus a Portuguese alias for
# the day-to-day API. Rejecting anything off-list keeps a typo from
# silently weakening a dossier's classification.
_VALID_CLASSIFICATIONS: frozenset[str] = frozenset(
    {
        "PUBLIC",
        "RESTRICTED",
        "CONFIDENTIAL",
        "SECRET",
        # Portuguese aliases retained for parity with the modelling doc /
        # legacy callers; service-layer code maps them through unchanged
        # so the audit trail records exactly what the caller asked for.
        "PUBLICO",
        "RESTRITO",
        "CONFIDENCIAL",
        "SECRETO",
    }
)


# Initial state for a newly-minted dossier. ``DRAFT`` is the only state we
# emit at creation; transitions to ``FINAL`` / ``REVOKED`` belong to a
# follow-up service call (out of scope for #74).
_INITIAL_STATUS = "DRAFT"
_SUPERSEDED_STATUS = "SUPERSEDED"


class DossierError(ValueError):
    """Base for service-level domain errors. Inherits ``ValueError`` so
    existing callers with broad ``except ValueError`` blocks keep working."""


class UnknownSearchError(DossierError):
    """Raised when ``id_busca`` does not match any row in ``searches``."""


class DossierAlreadyExistsError(DossierError):
    """Raised when a dossier already exists for the given search.

    Surfaces the 1:1 cardinality (per #74 / #108) as a clean domain error
    rather than relying on the DB UNIQUE violation. The DB constraint is
    still the authoritative safety net.
    """


class InvalidClassificationError(DossierError):
    """Raised when ``classificacao`` is not in :data:`_VALID_CLASSIFICATIONS`."""


class InvalidDossierRevisionError(DossierError):
    """Raised when a dossier revision request violates chain-of-custody rules."""


def create_dossier(
    db: Session,
    id_busca: int,
    id_gerado_por: int,
    arquivo_bytes: bytes,
    classificacao: str,
    *,
    publisher: KafkaEventPublisher | None = None,
    allow_revision: bool = False,
    supersedes_dossier_id: int | None = None,
    revision_metadata: dict[str, Any] | None = None,
) -> Dossier:
    """Persist the metadata anchor for a generated PDF dossier.

    Order of operations:

    1. Validate ``classificacao`` against the allow-list.
    2. Validate the search exists (clean error vs. raw FK violation).
    3. Reject duplicate dossiers up front — DB UNIQUE on ``search_id``
       still catches the race, but a service-side check yields a typed
       domain error instead of an :class:`IntegrityError`.
    4. Hand the bytes to ``fazer_upload_dossier`` — the storage layer
       computes SHA-256, applies Object Lock COMPLIANCE with the 5-year
       retention window, and returns ``{caminho_storage, hash}``.
    5. Persist the ``Dossier`` row with ``status="DRAFT"``,
       ``tsa_token=None`` (#69 owns wiring), and the storage-returned
       hash + path.
    6. Audit ``dossier.create``.
    """
    if classificacao not in _VALID_CLASSIFICATIONS:
        raise InvalidClassificationError(f"classificacao={classificacao!r} not in {sorted(_VALID_CLASSIFICATIONS)}")

    search = db.get(Search, id_busca)
    if search is None:
        raise UnknownSearchError(f"searches id={id_busca} not found")

    latest_existing = db.execute(
        select(Dossier.id).where(Dossier.search_id == id_busca, Dossier.is_latest_version.is_(True))
    ).first()
    if latest_existing is not None and not allow_revision:
        raise DossierAlreadyExistsError(f"a latest dossier already exists for search id={id_busca}")

    upload = fazer_upload_dossier(id_busca, arquivo_bytes, "relatorio_final.pdf")
    tsa_token = _timestamp_pdf(arquivo_bytes)
    version_number = _next_dossier_version(db, id_busca)

    dossier = Dossier(
        search_id=id_busca,
        generated_by=id_gerado_por,
        status=_INITIAL_STATUS,
        classification=classificacao,
        version_number=version_number,
        is_latest_version=True,
        supersedes_dossier_id=supersedes_dossier_id,
        revision_metadata=revision_metadata or {},
        size_bytes=len(arquivo_bytes),
        tsa_token=tsa_token,
        storage_path=upload["caminho_storage"],
        sha256=upload["hash"],
    )
    db.add(dossier)
    db.flush()

    record_audit(
        db,
        action="dossier.create",
        target_table="dossiers",
        target_id=dossier.id,
        user_id=id_gerado_por,
        ip=None,
        user_agent=None,
        details={
            "search_id": id_busca,
            "classification": classificacao,
            "version_number": dossier.version_number,
            "supersedes_dossier_id": supersedes_dossier_id,
            "size_bytes": dossier.size_bytes,
            "sha256": dossier.sha256,
        },
    )

    # Notify SSE subscribers that the dossier exists. Publisher is
    # optional — call sites that don't have one yet (tests, CLI tools)
    # pass ``None`` and the helper short-circuits.
    publish_event(
        publisher,
        event_type=EventType.DOSSIER_GENERATION_STARTED,
        search_id=id_busca,
        dossier_id=dossier.id,
        user_id=id_gerado_por,
        details={
            "classification": classificacao,
            "size_bytes": dossier.size_bytes,
        },
    )
    return dossier


def _timestamp_pdf(arquivo_bytes: bytes) -> str:
    """Return a base64 RFC 3161 token for the rendered PDF bytes."""
    try:
        from src.icp.icp_signature import timestamp_signature  # noqa: PLC0415

        return base64.b64encode(timestamp_signature(arquivo_bytes)).decode("ascii")
    except Exception as exc:  # noqa: BLE001
        logger.warning("dossier_tsa_timestamp_failed", error=str(exc))
        raise DossierError(f"dossier_tsa_timestamp_failed:{type(exc).__name__}") from exc


def _next_dossier_version(db: Session, search_id: int) -> int:
    current = db.execute(select(func.max(Dossier.version_number)).where(Dossier.search_id == search_id)).scalar_one()
    return int(current or 0) + 1


def validate_revision_request(
    db: Session,
    *,
    dossier: Dossier,
    justification: str,
    omitted_evidence_ids: list[int],
    omitted_collection_result_ids: list[int],
) -> None:
    """Validate revision inputs without mutating raw evidence/results."""
    if dossier.status != "FINAL" or not dossier.tsa_token:
        raise InvalidDossierRevisionError("dossier_not_final_or_unstamped")
    if not dossier.is_latest_version:
        raise InvalidDossierRevisionError("dossier_not_latest")
    if not justification.strip():
        raise InvalidDossierRevisionError("revision_justification_required")
    if not omitted_evidence_ids and not omitted_collection_result_ids:
        raise InvalidDossierRevisionError("revision_omissions_required")

    if omitted_evidence_ids:
        found = set(
            db.execute(
                select(Evidence.id).where(
                    Evidence.search_id == dossier.search_id,
                    Evidence.id.in_(omitted_evidence_ids),
                )
            ).scalars()
        )
        missing = sorted(set(omitted_evidence_ids) - found)
        if missing:
            raise InvalidDossierRevisionError(f"evidence_ids_outside_search:{missing}")

    if omitted_collection_result_ids:
        found = set(
            db.execute(
                select(CollectionResult.id).where(
                    CollectionResult.search_id == dossier.search_id,
                    CollectionResult.id.in_(omitted_collection_result_ids),
                )
            ).scalars()
        )
        missing = sorted(set(omitted_collection_result_ids) - found)
        if missing:
            raise InvalidDossierRevisionError(f"collection_result_ids_outside_search:{missing}")


def supersede_previous_version(
    db: Session,
    *,
    previous_dossier: Dossier,
    new_dossier: Dossier,
    requested_by_user_id: int,
    justification: str,
    omitted_evidence_ids: list[int],
    omitted_collection_result_ids: list[int],
) -> None:
    """Atomically mark the old version as superseded and audit the revision."""
    previous_dossier.status = _SUPERSEDED_STATUS
    previous_dossier.is_latest_version = False
    new_dossier.status = "FINAL"
    new_dossier.is_latest_version = True
    db.flush()

    record_audit(
        db,
        action="dossier.revision_completed",
        target_table="dossiers",
        target_id=new_dossier.id,
        user_id=requested_by_user_id,
        ip=None,
        user_agent=None,
        details={
            "search_id": previous_dossier.search_id,
            "previous_dossier_id": previous_dossier.id,
            "new_dossier_id": new_dossier.id,
            "previous_version_number": previous_dossier.version_number,
            "new_version_number": new_dossier.version_number,
            "justification": justification,
            "omitted_evidence_ids": omitted_evidence_ids,
            "omitted_collection_result_ids": omitted_collection_result_ids,
        },
    )


def get_dossier_por_id(db: Session, id_dossie: int) -> Dossier | None:
    """Fetch a dossier by its primary key. Returns ``None`` for unknown ids
    so callers can branch on existence without catching exceptions."""
    return db.get(Dossier, id_dossie)


def get_dossier_por_busca(db: Session, id_busca: int) -> Dossier | None:
    """Fetch the latest dossier for a given search."""
    stmt = select(Dossier).where(Dossier.search_id == id_busca, Dossier.is_latest_version.is_(True))
    return db.execute(stmt).scalar_one_or_none()


def _collect_sources_for_search(
    db: Session,
    id_busca: int,
    *,
    omitted_collection_result_ids: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Per-source rows for ``id_busca`` — the CollectionResult × Source projection."""
    stmt = (
        select(CollectionResult.id, Source.id, Source.name, CollectionResult.status)
        .join(Source, Source.id == CollectionResult.source_id, isouter=True)
        .where(CollectionResult.search_id == id_busca)
        .order_by(CollectionResult.id.asc())
    )
    if omitted_collection_result_ids:
        stmt = stmt.where(CollectionResult.id.not_in(omitted_collection_result_ids))
    rows = db.execute(stmt).all()
    return [
        {
            "id": collection_id,
            "name": source_name or "(desconhecida)",
            "status": collection_status,
        }
        for collection_id, source_id, source_name, collection_status in rows
    ]


def preparar_dados_para_relatorio(
    db: Session,
    id_busca: int,
    *,
    omitted_evidence_ids: set[int] | None = None,
    omitted_collection_result_ids: set[int] | None = None,
    revision_justification: str | None = None,
) -> dict[str, Any]:
    """Aggregate everything the PDF engine (#17) needs to render a dossier.

    Returns a plain dict so the rendering layer can stay free of ORM
    coupling. Schema:

    .. code-block:: python

        {
            "search": {"id": int, "query": str, "status": str, "created_at": datetime, ...},
            "criteria": [{"criterion_type": str, "criterion_value": str}, ...],
            "evidences": [
                {
                    "id": int,
                    "source": str,
                    "source_url": str,
                    "sha256": str,
                    "tsa_token": Optional[str],
                    "tsa_cert_serial": Optional[str],
                    "tsa_cert_issuer": Optional[str],
                    "tsa_cert_not_after": Optional[datetime],
                    "verification_status": Optional[str],
                    "collected_by": Optional[int],
                    "collector_name": Optional[str],
                    "content_type": str,
                    "storage_path": str,
                    "created_at": datetime,
                },
                ...
            ],
            "inquiry": {
                "id": int,
                "code": str,
                "classification": Optional[str],
                "responsible_agent_id": Optional[int],
            } | None,
            "agent": {"id": int, "name": str, "role": str} | None,
            "sources": [{"id": int, "name": str, "status": str}, ...],
            "persons": [
                # Shape per ``list_persons_for_search_results``; ``sources`` is
                # the list of scraper names that surfaced the person, used by
                # the PDF's link-inference section (RF06).
                ...
            ],
        }

    Evidences are filtered by ``read_only=True`` — the closest available
    proxy for "CONSOLIDADA" status until #69 lands a dedicated
    ``verification_status`` column.
    """
    stmt = select(Search).options(joinedload(Search.criteria)).where(Search.id == id_busca)
    search = db.execute(stmt).unique().scalar_one_or_none()
    if search is None:
        raise UnknownSearchError(f"searches id={id_busca} not found")

    evidence_stmt = (
        select(Evidence, User.name)
        .join(User, User.id == Evidence.collected_by, isouter=True)
        .where(Evidence.search_id == id_busca, Evidence.read_only.is_(True))
        .order_by(Evidence.created_at.asc())
    )
    if omitted_evidence_ids:
        evidence_stmt = evidence_stmt.where(Evidence.id.not_in(omitted_evidence_ids))
    evidence_rows = list(db.execute(evidence_stmt).all())

    inquiry_payload: dict[str, Any] | None = None
    if search.inquiry_id is not None:
        inquiry = db.get(Inquiry, search.inquiry_id)
        if inquiry is not None:
            inquiry_payload = {
                "id": inquiry.id,
                "code": inquiry.code,
                "classification": inquiry.classification,
                "responsible_agent_id": inquiry.responsible_agent_id,
            }

    agent_payload: dict[str, Any] | None = None
    if search.created_by is not None:
        agent = db.get(User, search.created_by)
        if agent is not None:
            role_value = agent.role.value if hasattr(agent.role, "value") else str(agent.role)
            agent_payload = {"id": agent.id, "name": agent.name, "role": role_value}

    from src.persons import list_persons_for_search_results  # noqa: PLC0415

    return {
        "search": {
            "id": search.id,
            "inquiry_id": search.inquiry_id,
            "query": search.query,
            "status": search.status,
            "created_by": search.created_by,
            "created_at": search.created_at,
        },
        "criteria": [
            {"criterion_type": c.criterion_type, "criterion_value": c.criterion_value} for c in search.criteria
        ],
        "evidences": [
            {
                "id": e.id,
                "source": e.source,
                "source_url": e.source_url,
                "sha256": e.sha256,
                "tsa_token": e.tsa_token,
                "tsa_cert_serial": e.tsa_cert_serial,
                "tsa_cert_issuer": e.tsa_cert_issuer,
                "tsa_cert_not_after": e.tsa_cert_not_after,
                "verification_status": e.verification_status,
                "collected_by": e.collected_by,
                "collector_name": collector_name,
                "content_type": e.content_type,
                "storage_path": e.storage_path,
                "created_at": e.created_at,
            }
            for e, collector_name in evidence_rows
        ],
        "inquiry": inquiry_payload,
        "agent": agent_payload,
        "sources": _collect_sources_for_search(
            db,
            id_busca,
            omitted_collection_result_ids=omitted_collection_result_ids,
        ),
        "persons": list_persons_for_search_results(db, id_busca),
        "revision": {
            "justification": revision_justification,
            "omitted_evidence_ids": sorted(omitted_evidence_ids or set()),
            "omitted_collection_result_ids": sorted(omitted_collection_result_ids or set()),
        }
        if revision_justification
        else None,
    }


# Backend ``Dossier.status`` lifecycle is ``DRAFT`` (initial, while the
# worker is still building) → ``FINAL`` (worker succeeded, PDF in MinIO)
# / ``REVOKED`` (worker failed). The frontend-facing enum
# (``DossierStatus`` in ``frontend/src/api/types.ts``) is the user-facing
# rendering: completed / in_progress / failed. This map keeps the
# translation in one place so list/detail responses agree.
_DOSSIER_STATUS_TO_FRONTEND: dict[str, str] = {
    "DRAFT": "in_progress",
    "FINAL": "completed",
    "REVOKED": "failed",
    "SUPERSEDED": "completed",
}


def frontend_status(dossier_status: str) -> str:
    """Translate ``Dossier.status`` to the frontend enum value.

    Unknown statuses (a future ``IN_REVIEW`` etc.) fall back to
    ``in_progress`` so a partially-rolled-out backend doesn't 500 the
    entire listing on a single unmapped row.
    """
    return _DOSSIER_STATUS_TO_FRONTEND.get(dossier_status, "in_progress")


def can_view_dossier(
    *,
    requester_role: str,
    requester_id: int,
    requester_team_id: int | None,
    owner_id: int | None,
    owner_team_id: int | None,
) -> bool:
    """RBAC scope check for a single dossier (#163).

    Mirrors the list-scope semantics so detail / PDF endpoints stay in
    lockstep with list visibility:

    - ``ADMINISTRATOR`` — sees everything.
    - ``SUPERVISOR`` — sees own + any dossier whose owner shares the same
      ``team_id``. SUPERVISOR with ``team_id=None`` is a defensive empty
      set (no team → no scope), so the only thing they can see is their
      own.
    - ``INVESTIGATOR`` — sees own only.
    """
    if requester_role == "ADMINISTRATOR":
        return True
    if owner_id == requester_id:
        return True
    if requester_role == "SUPERVISOR":
        return requester_team_id is not None and owner_team_id == requester_team_id
    return False


def list_dossiers(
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
    inquiry_number: str | None = None,
    search_terms: str | None = None,
    text_search: str | None = None,
    status_filter: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Paginated, RBAC-filtered dossier list (#65, #163).

    RBAC scope:
    - ``INVESTIGATOR`` — only dossiers where ``generated_by == requester_id``.
    - ``SUPERVISOR`` — own dossiers + any dossier whose generator shares
      the requester's ``team_id`` (#163). A SUPERVISOR with
      ``requester_team_id=None`` falls back to own-only — defensive
      default so a misconfigured account never accidentally exposes
      other agents' work.
    - ``ADMINISTRATOR`` — all dossiers.

    Filters apply over the JOIN of ``dossiers`` × ``searches`` ×
    ``inquiries`` × ``search_criteria``. Status is the frontend-facing
    enum (``completed`` / ``in_progress`` / ``failed``); the function
    inverts it to the backend ``Dossier.status`` set before filtering.

    Returns ``(items, total)``: the page items already shaped for
    :class:`DossierListItemResponse` plus the total row count for
    pagination metadata. Caller does not need to commit.
    """
    if page < 1 or page_size < 1 or page_size > 200:
        raise ValueError(f"invalid_pagination:page={page}, page_size={page_size}")

    # Build WHERE clauses once, apply to both the count and the page
    # queries so they always agree.
    where_clauses: list[Any] = []

    # RBAC scope (must mirror :func:`can_view_dossier`).
    if requester_role == "INVESTIGATOR":
        where_clauses.append(Dossier.generated_by == requester_id)
    elif requester_role == "SUPERVISOR":
        if requester_team_id is None:
            # Defensive default: no team → own only.
            where_clauses.append(Dossier.generated_by == requester_id)
        else:
            # Same-team OR own (a supervisor without team_id on a
            # specific dossier's owner still sees rows they generated).
            where_clauses.append(or_(User.team_id == requester_team_id, Dossier.generated_by == requester_id))
    # ADMINISTRATOR — no scope clause.

    if date_from is not None:
        where_clauses.append(Dossier.created_at >= date_from)
    if date_to is not None:
        where_clauses.append(Dossier.created_at <= date_to)
    if inquiry_number:
        where_clauses.append(Inquiry.code.ilike(f"%{inquiry_number}%"))

    # Filter on a search criterion's value via a correlated EXISTS so a
    # dossier whose search has multiple criteria is matched once (not N
    # times by JOIN duplication).
    if search_terms:
        where_clauses.append(
            select(SearchCriterion.id)
            .where(
                SearchCriterion.search_id == Search.id,
                SearchCriterion.criterion_value.ilike(f"%{search_terms}%"),
            )
            .exists()
        )

    # Free-text search across inquiry_number AND search_terms.
    if text_search:
        token = f"%{text_search}%"
        criterion_match = (
            select(SearchCriterion.id)
            .where(
                SearchCriterion.search_id == Search.id,
                SearchCriterion.criterion_value.ilike(token),
            )
            .exists()
        )
        where_clauses.append(or_(Inquiry.code.ilike(token), criterion_match))

    if status_filter:
        backend_states = [
            backend for backend, frontend in _DOSSIER_STATUS_TO_FRONTEND.items() if frontend == status_filter
        ]
        if backend_states:
            where_clauses.append(Dossier.status.in_(backend_states))
        else:
            # Unknown status filter → empty result, not error: matches frontend
            # `'completed' | 'in_progress' | 'failed'` literal contract.
            where_clauses.append(Dossier.id.is_(None))

    # Total count BEFORE pagination so the envelope can drive a real pager.
    count_stmt = (
        select(func.count(Dossier.id))
        .select_from(Dossier)
        .join(Search, Search.id == Dossier.search_id)
        .join(Inquiry, Inquiry.id == Search.inquiry_id, isouter=True)
        .join(User, User.id == Dossier.generated_by, isouter=True)
        .where(*where_clauses)
    )
    total = int(db.execute(count_stmt).scalar_one())

    # Page query joins everything the list view renders in one round-trip.
    order = Dossier.created_at.asc() if sort_direction == "asc" else Dossier.created_at.desc()
    page_stmt = (
        select(Dossier, Search, Inquiry, User.name)
        .join(Search, Search.id == Dossier.search_id)
        .join(Inquiry, Inquiry.id == Search.inquiry_id, isouter=True)
        .join(User, User.id == Dossier.generated_by, isouter=True)
        .where(*where_clauses)
        .order_by(order, Dossier.id.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )

    rows = db.execute(page_stmt).all()

    # For each row, fetch search_terms via the search's criteria. Doing
    # this per-row is N+1 but the page is bounded to ``page_size`` (≤200);
    # eager-loading via subqueryload would also work but adds complexity.
    items: list[dict[str, Any]] = []
    for dossier, search, inquiry, agent_name in rows:
        criteria_values = list(
            db.execute(select(SearchCriterion.criterion_value).where(SearchCriterion.search_id == search.id)).scalars()
        )
        items.append(
            {
                "id": dossier.id,
                "search_id": dossier.search_id,
                "version_number": dossier.version_number,
                "is_latest_version": dossier.is_latest_version,
                "inquiry_number": inquiry.code if inquiry else "",
                "search_terms": criteria_values,
                "status": frontend_status(dossier.status),
                "classification": dossier.classification,
                "sha256": dossier.sha256,
                "size_bytes": dossier.size_bytes,
                "created_at": dossier.created_at,
                "created_by_agent_name": agent_name or "",
            }
        )

    return items, total


def get_dossier_detail(db: Session, dossier_id: int) -> tuple[dict[str, Any], int | None, int | None] | None:
    """Detail-view composition for ``GET /api/dossiers/{dossier_id}`` (#65, #163).

    JOINs Dossier × Search × Inquiry × User (generating agent) and
    fetches the matching ``SearchCriterion`` values, ``Evidence`` rows
    (filtered to ``read_only=True``, the chain-of-custody-locked set
    per :func:`preparar_dados_para_relatorio`), and per-source
    ``CollectionResult`` rows joined to ``Source`` for the
    ``sources[]`` array the frontend's :data:`DossierDetail.sources`
    expects.

    Returns ``(detail, owner_id, owner_team_id)`` so the router can
    apply RBAC against ``owner_id`` (= ``Dossier.generated_by``) and
    the owner's ``team_id`` (#163) without a second lookup. Returns
    ``None`` when the dossier id does not exist so the router can map
    to 404 without catching an exception.
    """
    row = db.execute(
        select(Dossier, Search, Inquiry, User.name, User.team_id)
        .join(Search, Search.id == Dossier.search_id)
        .join(Inquiry, Inquiry.id == Search.inquiry_id, isouter=True)
        .join(User, User.id == Dossier.generated_by, isouter=True)
        .where(Dossier.id == dossier_id)
    ).one_or_none()
    if row is None:
        return None
    dossier, search, inquiry, agent_name, owner_team_id = row

    criteria_values = list(
        db.execute(select(SearchCriterion.criterion_value).where(SearchCriterion.search_id == search.id)).scalars()
    )

    revision_metadata = dossier.revision_metadata or {}
    omitted_evidence_ids = set(revision_metadata.get("omitted_evidence_ids") or [])
    omitted_collection_result_ids = set(revision_metadata.get("omitted_collection_result_ids") or [])

    evidence_stmt = (
        select(Evidence)
        .where(Evidence.search_id == search.id, Evidence.read_only.is_(True))
        .order_by(Evidence.created_at.asc())
    )
    if omitted_evidence_ids:
        evidence_stmt = evidence_stmt.where(Evidence.id.not_in(omitted_evidence_ids))
    evidences = list(db.execute(evidence_stmt).scalars())

    # ``sources`` derived from CollectionResult rows for this search.
    # JOINs to Source (#90/#105 added it) for the human name; left-join
    # so a row whose source_id is null still surfaces with a placeholder.
    sources_payload = _collect_sources_for_search(
        db,
        search.id,
        omitted_collection_result_ids=omitted_collection_result_ids,
    )

    # Issue #220 — surface ETL Person rows alongside the existing
    # evidence + sources arrays so the dossier-detail page renders the
    # same confidence-graded entity list the live progress page does.
    # The helper is the single source of truth (also feeds
    # ``GET /api/searches/{id}/results`` per #56), so the wire shape
    # stays in sync across both surfaces.
    from src.persons import list_persons_for_search_results  # noqa: PLC0415

    persons_payload = list_persons_for_search_results(db, search.id)

    # Issue #232 — per-evidence person attribution. ``Evidence.person_id``
    # is the denormalised single-valued anchor (from #222); the M:N
    # join table ``evidence_persons`` carries the full set so a renderer
    # can attribute one evidence row to multiple persons (multi-person
    # scrapes, like a corporate registry naming a company + directors).
    # Group by ``evidence_id`` here so the API hands the consumer a
    # ready-shaped dict; ordering by ``person_id`` keeps the wire shape
    # deterministic for response caching.
    from database.models import EvidencePerson  # noqa: PLC0415

    evidence_ids = [e.id for e in evidences]
    person_ids_by_evidence: dict[int, list[int]] = {ev_id: [] for ev_id in evidence_ids}
    if evidence_ids:
        join_rows = db.execute(
            select(EvidencePerson.evidence_id, EvidencePerson.person_id)
            .where(EvidencePerson.evidence_id.in_(evidence_ids))
            .order_by(EvidencePerson.evidence_id.asc(), EvidencePerson.person_id.asc())
        ).all()
        for ev_id, p_id in join_rows:
            person_ids_by_evidence.setdefault(ev_id, []).append(p_id)

    detail = {
        "id": dossier.id,
        "search_id": dossier.search_id,
        "version_number": dossier.version_number,
        "is_latest_version": dossier.is_latest_version,
        "supersedes_dossier_id": dossier.supersedes_dossier_id,
        "revision_metadata": revision_metadata,
        "inquiry_number": inquiry.code if inquiry else "",
        "search_terms": criteria_values,
        "status": frontend_status(dossier.status),
        "classification": dossier.classification,
        "sha256": dossier.sha256,
        "size_bytes": dossier.size_bytes,
        "created_at": dossier.created_at,
        "created_by_agent_name": agent_name or "",
        "evidence_items": [
            {
                "id": e.id,
                "title": e.source,
                "sha256": e.sha256,
                "person_ids": person_ids_by_evidence.get(e.id, []),
            }
            for e in evidences
        ],
        "sources": sources_payload,
        "persons": persons_payload,
        "versions": _list_dossier_versions_for_search(db, search.id),
    }
    return detail, dossier.generated_by, owner_team_id


def _list_dossier_versions_for_search(db: Session, search_id: int) -> list[dict[str, Any]]:
    rows = list(
        db.execute(
            select(Dossier)
            .where(Dossier.search_id == search_id)
            .order_by(Dossier.version_number.desc(), Dossier.id.desc())
        ).scalars()
    )
    return [
        {
            "id": dossier.id,
            "version_number": dossier.version_number,
            "status": frontend_status(dossier.status),
            "backend_status": dossier.status,
            "is_latest_version": dossier.is_latest_version,
            "created_at": dossier.created_at,
            "sha256": dossier.sha256,
        }
        for dossier in rows
    ]
