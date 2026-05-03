"""Dossier consolidation service — issue #74.

Owns the create / read flow for the ``dossiers`` table plus the aggregator
that hands the PDF generation engine (#17) every fact it needs to render a
report.

Pattern matches :mod:`src.audit.service`, :mod:`src.persons.service`,
:mod:`src.investigacao.service`, and :mod:`src.coleta.service`:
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

from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload
from storage.services import fazer_upload_dossier

from database.models import Dossier, Evidence, Search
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

    existing = db.execute(select(Dossier.id).where(Dossier.search_id == id_busca)).first()
    if existing is not None:
        raise DossierAlreadyExistsError(f"a dossier already exists for search id={id_busca} (1:1 per #74)")

    upload = fazer_upload_dossier(id_busca, arquivo_bytes, "relatorio_final.pdf")

    dossier = Dossier(
        search_id=id_busca,
        generated_by=id_gerado_por,
        status=_INITIAL_STATUS,
        classification=classificacao,
        size_bytes=len(arquivo_bytes),
        tsa_token=None,  # populated by #69 wire-in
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
    """Fetch the (unique) dossier for a given search. Returns ``None`` when
    the search has no dossier yet."""
    stmt = select(Dossier).where(Dossier.search_id == id_busca)
    return db.execute(stmt).scalar_one_or_none()


def preparar_dados_para_relatorio(db: Session, id_busca: int) -> dict[str, Any]:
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
                    "content_type": str,
                    "storage_path": str,
                    "created_at": datetime,
                },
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

    evidences = list(
        db.execute(
            select(Evidence)
            .where(Evidence.search_id == id_busca, Evidence.read_only.is_(True))
            .order_by(Evidence.created_at.asc())
        ).scalars()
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
                "content_type": e.content_type,
                "storage_path": e.storage_path,
                "created_at": e.created_at,
            }
            for e in evidences
        ],
    }
