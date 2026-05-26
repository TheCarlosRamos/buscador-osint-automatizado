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

The generated PDF is timestamped with an RFC 3161 token before the row is
marked ``FINAL`` so every version has its own chain-of-custody anchor.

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
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload
from storage.services import fazer_upload_dossier

from database.models import (
    CollectionResult,
    Dossier,
    Evidence,
    EvidencePerson,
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
_FINAL_STATUS = "FINAL"
_REVOKED_STATUS = "REVOKED"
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


class UnknownDossierError(DossierError):
    """Raised when a dossier lookup by id/search_id misses."""


class InvalidDossierRevisionStateError(DossierError):
    """Raised when the requested dossier cannot be revised in its current state."""


class InvalidRevisionTargetsError(DossierError):
    """Raised when one or more excluded ids do not belong to the target search."""

    def __init__(self, *, field: str, invalid_ids: list[int]) -> None:
        self.field = field
        self.invalid_ids = invalid_ids
        joined = ",".join(str(item) for item in invalid_ids)
        super().__init__(f"invalid_revision_targets:{field}:{joined}")


def _dedupe_ids(raw_ids: list[int] | None) -> list[int]:
    """Order-preserving dedupe for exclusion-id lists."""
    if not raw_ids:
        return []
    seen: set[int] = set()
    ordered: list[int] = []
    for item in raw_ids:
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def _get_latest_dossier_query(search_id: int):
    return select(Dossier).where(Dossier.search_id == search_id, Dossier.is_latest_version.is_(True))


def _next_dossier_version(db: Session, search_id: int) -> int:
    current = db.execute(select(func.max(Dossier.version_number)).where(Dossier.search_id == search_id)).scalar_one()
    return int(current or 0) + 1


def _timestamp_pdf(arquivo_bytes: bytes) -> str:
    """Return a base64 RFC 3161 timestamp token for rendered PDF bytes."""
    try:
        from src.icp.icp_signature import timestamp_signature  # noqa: PLC0415

        return base64.b64encode(timestamp_signature(arquivo_bytes)).decode("ascii")
    except Exception as exc:  # noqa: BLE001
        logger.warning("dossier_tsa_timestamp_failed", error=str(exc))
        raise DossierError(f"dossier_tsa_timestamp_failed:{type(exc).__name__}") from exc


def _ensure_revision_targets_belong_to_search(
    db: Session,
    *,
    search_id: int,
    excluded_evidence_ids: list[int],
    excluded_result_ids: list[int],
) -> None:
    if excluded_evidence_ids:
        found_evidence_ids = set(
            db.execute(
                select(Evidence.id).where(Evidence.search_id == search_id, Evidence.id.in_(excluded_evidence_ids))
            ).scalars()
        )
        invalid = [item for item in excluded_evidence_ids if item not in found_evidence_ids]
        if invalid:
            raise InvalidRevisionTargetsError(field="excluded_evidence_ids", invalid_ids=invalid)

    if excluded_result_ids:
        found_result_ids = set(
            db.execute(
                select(CollectionResult.id).where(
                    CollectionResult.search_id == search_id,
                    CollectionResult.id.in_(excluded_result_ids),
                )
            ).scalars()
        )
        invalid = [item for item in excluded_result_ids if item not in found_result_ids]
        if invalid:
            raise InvalidRevisionTargetsError(field="excluded_result_ids", invalid_ids=invalid)


def _build_revision_metadata(
    *,
    justification: str,
    requested_by_user_id: int,
    parent_dossier_id: int,
    excluded_evidence_ids: list[int],
    excluded_result_ids: list[int],
) -> dict[str, Any]:
    return {
        "justification": justification,
        "requested_by_user_id": requested_by_user_id,
        "parent_dossier_id": parent_dossier_id,
        "requested_at": datetime.now(UTC).isoformat(),
        "excluded_evidence_ids": excluded_evidence_ids,
        "excluded_result_ids": excluded_result_ids,
    }


def attach_generated_pdf_to_dossier(
    db: Session,
    *,
    dossier: Dossier,
    arquivo_bytes: bytes,
    nome_arquivo_original: str = "relatorio_final.pdf",
) -> Dossier:
    """Upload ``arquivo_bytes`` and fill the pending dossier row in place."""
    upload = fazer_upload_dossier(dossier.search_id, arquivo_bytes, nome_arquivo_original)
    dossier.size_bytes = len(arquivo_bytes)
    dossier.tsa_token = _timestamp_pdf(arquivo_bytes)
    dossier.storage_path = upload["caminho_storage"]
    dossier.sha256 = upload["hash"]
    db.flush()
    return dossier


def get_revision_filters(dossier: Dossier) -> tuple[list[int], list[int]]:
    """Return the exclusion lists stored on a dossier revision."""
    metadata = dossier.revision_metadata or {}
    return _dedupe_ids(metadata.get("excluded_evidence_ids")), _dedupe_ids(metadata.get("excluded_result_ids"))


def approve_dossier(
    db: Session,
    *,
    search_id: int,
    dossier_id: int,
    approved_by_user_id: int,
    notes: str = "",
) -> tuple[Dossier, str]:
    """Mark a dossier as approved without creating a new revision.

    Stores approval metadata on the existing dossier row and sets the
    search status to 'approved'. Returns the dossier row and the ISO
    timestamp of approval.
    """
    dossier = db.execute(
        select(Dossier).where(Dossier.id == dossier_id, Dossier.search_id == search_id).with_for_update()
    ).scalar_one_or_none()
    if dossier is None:
        raise UnknownDossierError(f"dossier id={dossier_id} for search id={search_id} not found")

    if dossier.status != _FINAL_STATUS or not dossier.is_latest_version:
        raise InvalidDossierRevisionStateError(
            f"dossier id={dossier_id} must be {_FINAL_STATUS} and latest before approval"
        )

    approved_at = datetime.now(UTC).isoformat()
    existing_metadata: dict[str, Any] = dict(dossier.revision_metadata or {})
    existing_metadata["approval"] = {
        "approved_by": approved_by_user_id,
        "approved_at": approved_at,
        "notes": notes,
    }
    dossier.revision_metadata = existing_metadata

    search = db.get(Search, search_id)
    if search is not None:
        search.status = "approved"

    db.flush()

    record_audit(
        db,
        actor=f"user:{approved_by_user_id}",
        action="dossier.approved",
        target_table="dossiers",
        target_id=dossier_id,
        ip=None,
        user_agent=None,
        details={"notes": notes, "approved_at": approved_at},
    )

    logger.info("dossier.approved", dossier_id=dossier_id, search_id=search_id, user_id=approved_by_user_id)
    return dossier, approved_at


def request_dossier_revision(
    db: Session,
    *,
    search_id: int,
    dossier_id: int,
    requested_by_user_id: int,
    justification: str,
    excluded_evidence_ids: list[int] | None = None,
    excluded_result_ids: list[int] | None = None,
) -> Dossier:
    """Create a pending revision row and supersede the previous latest version."""
    dossier = db.execute(
        select(Dossier).where(Dossier.id == dossier_id, Dossier.search_id == search_id).with_for_update()
    ).scalar_one_or_none()
    if dossier is None:
        raise UnknownDossierError(f"dossier id={dossier_id} for search id={search_id} not found")

    if dossier.status != _FINAL_STATUS or not dossier.is_latest_version:
        raise InvalidDossierRevisionStateError(
            f"dossier id={dossier_id} must be {_FINAL_STATUS} and latest before revision"
        )
    if not justification.strip():
        raise InvalidDossierRevisionStateError("revision justification is required")

    deduped_evidence_ids = _dedupe_ids(excluded_evidence_ids)
    deduped_result_ids = _dedupe_ids(excluded_result_ids)
    _ensure_revision_targets_belong_to_search(
        db,
        search_id=search_id,
        excluded_evidence_ids=deduped_evidence_ids,
        excluded_result_ids=deduped_result_ids,
    )
    next_version_number = _next_dossier_version(db, search_id)

    dossier.is_latest_version = False
    dossier.status = _SUPERSEDED_STATUS
    try:
        db.flush()
    except IntegrityError as exc:
        raise InvalidDossierRevisionStateError(
            f"dossier id={dossier_id} was superseded by another concurrent revision"
        ) from exc

    new_dossier = Dossier(
        search_id=search_id,
        parent_dossier_id=dossier.id,
        generated_by=dossier.generated_by,
        status=_INITIAL_STATUS,
        classification=dossier.classification,
        version_number=next_version_number,
        is_latest_version=True,
        revision_metadata=_build_revision_metadata(
            justification=justification,
            requested_by_user_id=requested_by_user_id,
            parent_dossier_id=dossier.id,
            excluded_evidence_ids=deduped_evidence_ids,
            excluded_result_ids=deduped_result_ids,
        ),
        size_bytes=0,
        tsa_token=None,
        storage_path="",
        sha256="",
    )
    db.add(new_dossier)
    try:
        db.flush()
    except IntegrityError as exc:
        raise InvalidDossierRevisionStateError(
            f"dossier id={dossier_id} was superseded by another concurrent revision"
        ) from exc

    record_audit(
        db,
        action="dossier.revised",
        target_table="dossiers",
        target_id=new_dossier.id,
        user_id=requested_by_user_id,
        ip=None,
        user_agent=None,
        details={
            "search_id": search_id,
            "old_dossier_id": dossier.id,
            "new_dossier_id": new_dossier.id,
            "justification": justification,
            "excluded_evidence_ids": deduped_evidence_ids,
            "excluded_result_ids": deduped_result_ids,
        },
    )
    return new_dossier


def create_dossier(
    db: Session,
    id_busca: int,
    id_gerado_por: int,
    arquivo_bytes: bytes,
    classificacao: str,
    *,
    publisher: KafkaEventPublisher | None = None,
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
    5. Persist the ``Dossier`` row with ``status="DRAFT"`` and the
       storage-returned hash/path plus a fresh TSA token.
    6. Audit ``dossier.create``.
    """
    if classificacao not in _VALID_CLASSIFICATIONS:
        raise InvalidClassificationError(f"classificacao={classificacao!r} not in {sorted(_VALID_CLASSIFICATIONS)}")

    search = db.get(Search, id_busca)
    if search is None:
        raise UnknownSearchError(f"searches id={id_busca} not found")

    existing = db.execute(
        select(Dossier.id).where(Dossier.search_id == id_busca, Dossier.is_latest_version.is_(True))
    ).first()
    if existing is not None:
        raise DossierAlreadyExistsError(f"a latest dossier already exists for search id={id_busca}")

    dossier = Dossier(
        search_id=id_busca,
        generated_by=id_gerado_por,
        status=_INITIAL_STATUS,
        classification=classificacao,
        version_number=_next_dossier_version(db, id_busca),
        is_latest_version=True,
        revision_metadata={},
        size_bytes=0,
        tsa_token=None,
        storage_path="",
        sha256="",
    )
    db.add(dossier)
    db.flush()
    attach_generated_pdf_to_dossier(db, dossier=dossier, arquivo_bytes=arquivo_bytes)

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


def get_dossier_por_id(db: Session, id_dossie: int) -> Dossier | None:
    """Fetch a dossier by its primary key. Returns ``None`` for unknown ids
    so callers can branch on existence without catching exceptions."""
    return db.get(Dossier, id_dossie)


def get_dossier_por_busca(db: Session, id_busca: int) -> Dossier | None:
    """Fetch the latest dossier version for a search, if any."""
    stmt = _get_latest_dossier_query(id_busca)
    return db.execute(stmt).scalar_one_or_none()


def _collect_sources_for_search(
    db: Session,
    id_busca: int,
    *,
    excluded_result_ids: list[int] | None = None,
) -> list[dict[str, Any]]:
    """Per-source rows for ``id_busca`` — the CollectionResult × Source projection."""
    stmt = (
        select(CollectionResult.id, Source.id, Source.name, CollectionResult.status)
        .join(Source, Source.id == CollectionResult.source_id, isouter=True)
        .where(CollectionResult.search_id == id_busca)
        .order_by(CollectionResult.id.asc())
    )
    if excluded_result_ids:
        stmt = stmt.where(CollectionResult.id.notin_(excluded_result_ids))
    rows = db.execute(stmt).all()
    return [
        {
            "id": source_id if source_id is not None else collection_id,
            "name": source_name or "(desconhecida)",
            "status": collection_status,
        }
        for collection_id, source_id, source_name, collection_status in rows
    ]


def _collect_results_for_search(
    db: Session,
    id_busca: int,
    *,
    excluded_result_ids: list[int] | None = None,
) -> list[dict[str, Any]]:
    stmt = (
        select(CollectionResult, Source.name)
        .join(Source, Source.id == CollectionResult.source_id, isouter=True)
        .where(CollectionResult.search_id == id_busca)
        .order_by(CollectionResult.collected_at.asc(), CollectionResult.id.asc())
    )
    if excluded_result_ids:
        stmt = stmt.where(CollectionResult.id.notin_(excluded_result_ids))
    rows = db.execute(stmt).all()

    content_hashes = sorted({result.content_hash for result, _source_name in rows if result.content_hash})
    person_ids_by_content_hash: dict[str, list[int]] = {content_hash: [] for content_hash in content_hashes}
    if content_hashes:
        person_rows = db.execute(
            select(Evidence.sha256, EvidencePerson.person_id)
            .join(EvidencePerson, EvidencePerson.evidence_id == Evidence.id)
            .where(Evidence.search_id == id_busca, Evidence.sha256.in_(content_hashes))
            .order_by(Evidence.sha256.asc(), EvidencePerson.person_id.asc())
        ).all()
        for content_hash, person_id in person_rows:
            ids = person_ids_by_content_hash.setdefault(content_hash, [])
            if person_id not in ids:
                ids.append(person_id)

    return [
        {
            "id": result.id,
            "source": source_name or "(desconhecida)",
            "source_name": source_name or "(desconhecida)",
            "status": result.status,
            "title": source_name or f"Resultado {result.id}",
            "raw_data": result.raw_data or {},
            "content_hash": result.content_hash,
            "size_bytes": result.size_bytes,
            "person_ids": person_ids_by_content_hash.get(result.content_hash, []),
            "collected_at": result.collected_at,
        }
        for result, source_name in rows
    ]


def preparar_dados_para_relatorio(
    db: Session,
    id_busca: int,
    *,
    excluded_evidence_ids: list[int] | None = None,
    excluded_result_ids: list[int] | None = None,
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
            "source_results": [
                {
                    "id": int,
                    "source": str,
                    "status": str,
                    "raw_data": dict,
                    "content_hash": str,
                    "size_bytes": int,
                    "collected_at": datetime,
                },
                ...
            ],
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
    if excluded_evidence_ids:
        evidence_stmt = evidence_stmt.where(Evidence.id.notin_(excluded_evidence_ids))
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

    collection_results_payload = _collect_results_for_search(
        db,
        id_busca,
        excluded_result_ids=excluded_result_ids,
    )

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
        "sources": _collect_sources_for_search(db, id_busca, excluded_result_ids=excluded_result_ids),
        "source_results": collection_results_payload,
        "collection_results": collection_results_payload,
        "persons": list_persons_for_search_results(db, id_busca),
        "revision": {
            "justification": revision_justification,
            "omitted_evidence_ids": sorted(excluded_evidence_ids or []),
            "omitted_collection_result_ids": sorted(excluded_result_ids or []),
        }
        if revision_justification or excluded_evidence_ids or excluded_result_ids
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


def frontend_status(dossier_status: str, revision_metadata: dict[str, Any] | None = None) -> str:
    """Translate ``Dossier.status`` to the frontend enum value.

    When the dossier carries approval metadata (revision_metadata['approval']),
    FINAL maps to 'approved' instead of 'completed'.

    Unknown statuses fall back to ``in_progress`` so a partially-rolled-out
    backend doesn't 500 the entire listing on a single unmapped row.
    """
    if dossier_status == "FINAL" and (revision_metadata or {}).get("approval"):
        return "approved"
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
    where_clauses: list[Any] = [Dossier.is_latest_version.is_(True)]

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
                "status": frontend_status(dossier.status, dossier.revision_metadata),
                "classification": dossier.classification,
                "sha256": dossier.sha256 or "",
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
    excluded_evidence_ids, excluded_result_ids = get_revision_filters(dossier)

    criteria_values = list(
        db.execute(select(SearchCriterion.criterion_value).where(SearchCriterion.search_id == search.id)).scalars()
    )

    evidence_stmt = (
        select(Evidence)
        .where(Evidence.search_id == search.id, Evidence.read_only.is_(True))
        .order_by(Evidence.created_at.asc())
    )
    if excluded_evidence_ids:
        evidence_stmt = evidence_stmt.where(Evidence.id.notin_(excluded_evidence_ids))
    evidences = list(db.execute(evidence_stmt).scalars())

    # ``sources`` derived from CollectionResult rows for this search.
    # JOINs to Source (#90/#105 added it) for the human name; left-join
    # so a row whose source_id is null still surfaces with a placeholder.
    sources_payload = _collect_sources_for_search(db, search.id, excluded_result_ids=excluded_result_ids)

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
        "parent_dossier_id": dossier.parent_dossier_id,
        "inquiry_number": inquiry.code if inquiry else "",
        "search_terms": criteria_values,
        "status": frontend_status(dossier.status, dossier.revision_metadata),
        "classification": dossier.classification,
        "sha256": dossier.sha256 or "",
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
        "collection_results": _collect_results_for_search(
            db,
            search.id,
            excluded_result_ids=excluded_result_ids,
        ),
        "sources": sources_payload,
        "persons": persons_payload,
    }
    return detail, dossier.generated_by, owner_team_id


def list_dossier_versions_for_search(db: Session, search_id: int) -> list[dict[str, Any]]:
    """Return all dossier versions for a search, newest first."""
    rows = db.execute(
        select(Dossier, User.name)
        .join(User, User.id == Dossier.generated_by, isouter=True)
        .where(Dossier.search_id == search_id)
        .order_by(Dossier.version_number.desc(), Dossier.id.desc())
    ).all()
    return [
        {
            "id": dossier.id,
            "search_id": dossier.search_id,
            "version_number": dossier.version_number,
            "status": frontend_status(dossier.status, dossier.revision_metadata),
            "is_latest_version": dossier.is_latest_version,
            "created_at": dossier.created_at,
            "created_by_agent_name": agent_name or "",
            "sha256": dossier.sha256 or "",
            "size_bytes": dossier.size_bytes,
            "parent_dossier_id": dossier.parent_dossier_id,
            "revision_metadata": dossier.revision_metadata or {},
        }
        for dossier, agent_name in rows
    ]
