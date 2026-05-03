"""Collection + evidence service — issue #73.

Owns the OSINT capture pipeline:

- Raw scrape JSON ``->`` ``temporary_collection_results`` (staging).
- Failure tracking on the temporary row (attempts, last_error).
- Promotion of a temporary row to ``collection_results`` (durable,
  chain-of-custody-eligible).
- Capture of the binary anchor as an ``Evidence`` row whose bytes live in
  the MinIO WORM bucket.

Pattern matches :mod:`src.audit.service` / :mod:`src.persons.service` /
:mod:`src.investigacao.service`: module-level functions, sync ``Session``,
ORM returns (no Pydantic), caller owns ``commit()``. Side effects are
audit-logged.

Portuguese ↔ English mapping:

    RESULTADO_COLETA_TEMPORARIA -> temporary_collection_results
    RESULTADO_COLETA            -> collection_results
    EVIDENCIA                   -> evidences

Function names retain the Portuguese form mandated by the issue spec.

Out of scope (#69 owns):
- ``Evidence.tsa_token`` is initialised to ``None``; the actual TSA call
  (``timestamp_signature``), Object-Lock-on-evidence, and the
  ``verify_evidence`` endpoint belong to issue #69.
- The Evidence model has no ``verification_status`` column today
  (#69 will add it). :func:`update_status_evidencia` therefore operates on
  the ``read_only`` boolean as the closest available proxy — the audit log
  carries the human-readable status string for traceability.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy.orm import Session
from storage.services import fazer_upload_evidencia

from database.models import (
    CollectionResult,
    Evidence,
    TemporaryCollectionResult,
)
from src.audit import record_audit

logger = structlog.get_logger(__name__)


# Default retention for staging rows. Aligned with the #79 pruning routine
# (operates on ``expires_at``). 30 days is conservative — long enough for a
# slow human-in-the-loop review, short enough that orphaned staging data
# does not accumulate. Callers can override by setting ``expires_at`` after
# the row is returned.
_DEFAULT_TEMPORARY_RETENTION_DAYS = 30


# Allow-list of the lifecycle states a caller can transition Evidence into.
# The right-hand value is the resulting ``read_only`` boolean — true when
# the evidence is locked from amendment, false when it's actively under
# review. The string label itself is preserved in the audit trail so the
# downstream observer (#69's ``verify_evidence`` endpoint) can replay the
# transition history once a real ``verification_status`` column exists.
_EVIDENCE_STATUS_TO_READ_ONLY: dict[str, bool] = {
    "CONSOLIDADA": True,
    "DESCARTADA": True,  # discarded → still locked (no edits)
    "EM_ANALISE": False,  # under review → mutable
    "AGUARDANDO_ASSINATURA": False,  # pre-TSA, awaiting #69 wire-in
}


# Required metadata keys for :func:`create_evidencia`. Missing keys raise
# :class:`EvidenceError` so the API layer gets a clear 4xx instead of a
# vague IntegrityError when ``Evidence.source`` (NOT NULL) is missing.
_REQUIRED_EVIDENCE_METADATA: tuple[str, ...] = (
    "source",
    "source_url",
    "content_type",
    "nome_arquivo",
)


class ColetaError(ValueError):
    """Base for service-level domain errors. Inherits ``ValueError`` so existing
    callers with broad ``except ValueError`` blocks keep working."""


class UnknownTemporaryResultError(ColetaError):
    """Raised when ``id_resultado_temp`` does not match any temporary row."""


class EvidenceError(ColetaError):
    """Base for evidence-flow errors (missing metadata, unknown FK target)."""


class UnknownEvidenceError(EvidenceError):
    """Raised when ``id_evidencia`` does not match any row."""


def save_resultado_temporario(
    db: Session,
    id_busca: int,
    id_fonte: int,
    dados_brutos: dict[str, Any],
) -> TemporaryCollectionResult:
    """Persist a raw scrape payload in the staging table.

    ``status`` starts at ``"pending"`` so :func:`consolidar_resultado` can
    later flip it to ``"consolidated"`` (the only path off the pending
    state). ``attempts`` starts at 1 — the producer has just made a
    successful HTTP call, even if the JSON is later rejected by ETL.
    """
    expires_at = datetime.now(UTC) + timedelta(days=_DEFAULT_TEMPORARY_RETENTION_DAYS)
    row = TemporaryCollectionResult(
        search_id=id_busca,
        source_id=id_fonte,
        status="pending",
        raw_data=dados_brutos,
        attempts=1,
        collected_at=datetime.now(UTC),
        expires_at=expires_at,
    )
    db.add(row)
    db.flush()

    record_audit(
        db,
        actor="system:coleta",
        action="collection.save_temporary",
        target_table="temporary_collection_results",
        target_id=row.id,
        ip=None,
        user_agent=None,
        details={"search_id": id_busca, "source_id": id_fonte},
    )
    return row


def registrar_falha_coleta(
    db: Session,
    id_resultado_temp: int,
    erro: str,
) -> TemporaryCollectionResult:
    """Increment ``attempts`` and record the failure message on a temporary
    row. Status is left untouched so the row stays eligible for retry by
    whatever scheduler owns the scraper queue."""
    row = db.get(TemporaryCollectionResult, id_resultado_temp)
    if row is None:
        raise UnknownTemporaryResultError(f"temporary_collection_results id={id_resultado_temp} not found")

    row.attempts = (row.attempts or 0) + 1
    row.last_error = erro
    db.flush()

    record_audit(
        db,
        actor="system:coleta",
        action="collection.failure",
        target_table="temporary_collection_results",
        target_id=row.id,
        ip=None,
        user_agent=None,
        details={"attempt": row.attempts, "search_id": row.search_id},
    )
    return row


def consolidar_resultado(db: Session, id_temporario: int) -> CollectionResult:
    """Promote a temporary scrape row to the durable ``collection_results``
    table. The temporary row's status is flipped to ``"consolidated"`` so
    the pruner (#79) skips it — the canonical record now lives on the
    durable table, which is explicitly excluded from pruning per #107."""
    temp = db.get(TemporaryCollectionResult, id_temporario)
    if temp is None:
        raise UnknownTemporaryResultError(f"temporary_collection_results id={id_temporario} not found")

    # ``content_hash`` is required on the durable table but nullable on the
    # temporary one. If the producer didn't pre-compute, derive it from the
    # raw_data JSON canonical form so the durable hash is still stable.
    content_hash = temp.content_hash
    if not content_hash:
        import json

        canonical = json.dumps(temp.raw_data, sort_keys=True, ensure_ascii=False).encode("utf-8")
        content_hash = hashlib.sha256(canonical).hexdigest()

    durable = CollectionResult(
        search_id=temp.search_id,
        source_id=temp.source_id,
        status="consolidated",
        raw_data=temp.raw_data,
        size_bytes=temp.size_bytes or 0,
        content_hash=content_hash,
        attempts=temp.attempts,
        last_error=temp.last_error,
        collected_at=temp.collected_at,
    )
    db.add(durable)

    temp.status = "consolidated"
    db.flush()

    record_audit(
        db,
        actor="system:coleta",
        action="collection.consolidate",
        target_table="collection_results",
        target_id=durable.id,
        ip=None,
        user_agent=None,
        details={"temporary_id": temp.id, "search_id": temp.search_id},
    )
    return durable


def create_evidencia(
    db: Session,
    id_resultado: int,
    id_coletado_por: int,
    arquivo_bytes: bytes,
    metadados: dict[str, Any],
) -> Evidence:
    """Capture a binary anchor as an ``Evidence`` row.

    Order of operations is critical for chain-of-custody:

    1. Look up the ``CollectionResult`` to find the ``search_id`` we belong to.
       (No FK from ``Evidence`` to ``CollectionResult`` exists yet — Evidence
       links directly to ``Search``. We trust the resultado linkage to derive
       it.)
    2. Validate ``metadados`` carries every NOT NULL column the ORM needs.
    3. Compute SHA-256 of the bytes **before** they reach object storage so
       the hash on disk matches the hash in the DB.
    4. Upload to MinIO (raises on failure → no DB row written).
    5. Persist the ``Evidence`` row with ``tsa_token=None`` (#69 will wire in
       the actual TSA call) and ``read_only=True``.
    6. Audit ``evidence.create``.

    A failure between step 4 and step 5 leaves an orphan blob in MinIO; the
    pruner / #69's verification endpoint will surface it. We accept that
    asymmetry — undoing a successful upload is its own contract and is
    deferred to #69.
    """
    resultado = db.get(CollectionResult, id_resultado)
    if resultado is None:
        raise EvidenceError(f"collection_results id={id_resultado} not found")

    missing = [k for k in _REQUIRED_EVIDENCE_METADATA if k not in metadados]
    if missing:
        raise EvidenceError(f"metadados missing required keys: {missing}")

    sha256 = hashlib.sha256(arquivo_bytes).hexdigest()
    storage_path = fazer_upload_evidencia(
        resultado.search_id,
        metadados["nome_arquivo"],
        arquivo_bytes,
    )

    evidence = Evidence(
        search_id=resultado.search_id,
        collected_by=id_coletado_por,
        source=metadados["source"],
        source_url=metadados["source_url"],
        content_type=metadados["content_type"],
        storage_path=storage_path,
        sha256=sha256,
        tsa_token=None,  # populated by #69 wire-in
        read_only=True,
    )
    db.add(evidence)
    db.flush()

    record_audit(
        db,
        action="evidence.create",
        target_table="evidences",
        target_id=evidence.id,
        evidence_id=evidence.id,
        user_id=id_coletado_por,
        ip=None,
        user_agent=None,
        details={
            "search_id": resultado.search_id,
            "resultado_id": id_resultado,
            "size_bytes": len(arquivo_bytes),
            "sha256": sha256,
        },
    )
    return evidence


def update_status_evidencia(
    db: Session,
    id_evidencia: int,
    novo_status: str,
) -> Evidence:
    """Transition an evidence row's logical state.

    Operates on ``Evidence.read_only`` because the model has no
    ``verification_status`` column yet (#69 will add it). The string
    ``novo_status`` is preserved in the audit log so the eventual
    verification endpoint can replay history.

    Storage is intentionally not touched — once the bytes are in the WORM
    bucket they stay there for the retention window regardless of the row's
    logical state.
    """
    if novo_status not in _EVIDENCE_STATUS_TO_READ_ONLY:
        raise EvidenceError(f"novo_status={novo_status!r} not in {sorted(_EVIDENCE_STATUS_TO_READ_ONLY)}")

    evidence = db.get(Evidence, id_evidencia)
    if evidence is None:
        raise UnknownEvidenceError(f"evidences id={id_evidencia} not found")

    previous_read_only = evidence.read_only
    evidence.read_only = _EVIDENCE_STATUS_TO_READ_ONLY[novo_status]
    db.flush()

    record_audit(
        db,
        actor="system:coleta",
        action="evidence.update_status",
        target_table="evidences",
        target_id=evidence.id,
        evidence_id=evidence.id,
        ip=None,
        user_agent=None,
        details={
            "status_label": novo_status,
            "read_only_from": previous_read_only,
            "read_only_to": evidence.read_only,
        },
    )
    return evidence
