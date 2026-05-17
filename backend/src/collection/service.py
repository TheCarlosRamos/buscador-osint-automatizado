"""Collection + evidence service — issue #73.

Owns the OSINT capture pipeline:

- Raw scrape JSON ``->`` ``temporary_collection_results`` (staging).
- Failure tracking on the temporary row (attempts, last_error).
- Promotion of a temporary row to ``collection_results`` (durable,
  chain-of-custody-eligible).
- Capture of the binary anchor as an ``Evidence`` row whose bytes live in
  the MinIO WORM bucket.

Pattern matches :mod:`src.audit.service` / :mod:`src.persons.service` /
:mod:`src.investigation.service`: module-level functions, sync ``Session``,
ORM returns (no Pydantic), caller owns ``commit()``. Side effects are
audit-logged.

Portuguese ↔ English mapping:

    RESULTADO_COLETA_TEMPORARIA -> temporary_collection_results
    RESULTADO_COLETA            -> collection_results
    EVIDENCIA                   -> evidences

Function names retain the Portuguese form mandated by the issue spec.

Storage integration (#69 wired in PR A): :func:`fazer_upload_evidencia`
now computes SHA-256, calls ``timestamp_signature``, applies Object Lock
COMPLIANCE, and returns ``{caminho_storage, hash, tsa_token}``.
:func:`create_evidencia` consumes that dict directly.

Lifecycle status (#69 PR B added the column):
:func:`update_status_evidencia` writes ``Evidence.verification_status``;
the Portuguese label is preserved in the audit log so the verification
endpoint can replay history.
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
from src.events import EventType, publish_event
from src.events.kafka import KafkaEventPublisher

logger = structlog.get_logger(__name__)


# Default retention for staging rows. Aligned with the #79 pruning routine
# (operates on ``expires_at``). 30 days is conservative — long enough for a
# slow human-in-the-loop review, short enough that orphaned staging data
# does not accumulate. Callers can override by setting ``expires_at`` after
# the row is returned.
_DEFAULT_TEMPORARY_RETENTION_DAYS = 30


# Allow-list of the lifecycle labels a caller can transition Evidence
# into. Maps the Portuguese label (the API surface) to the canonical
# ``verification_status`` value persisted on the row by #69. The audit
# trail records the original Portuguese label so the verification
# endpoint can replay the timeline.
_EVIDENCE_STATUS_TO_VERIFICATION: dict[str, str | None] = {
    "CONSOLIDADA": "VALID",
    "DESCARTADA": "TAMPERED",  # discarded — failed verification or revoked
    "EM_ANALISE": "UNVERIFIED",  # under review — not yet verified
    "AGUARDANDO_ASSINATURA": None,  # pre-TSA — slot left null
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


def persist_evidencia(
    db: Session,
    *,
    search_id: int,
    source: str,
    source_url: str,
    content_type: str,
    storage_path: str,
    sha256: str,
    size_bytes: int,
    tsa_token: str | None,
    tsa_cert_serial: str | None = None,
    tsa_cert_issuer: str | None = None,
    tsa_cert_not_after: datetime | None = None,
    tsa_url_used: str | None = None,
    user_id: int | None = None,
    actor: str | None = None,
    extra_details: dict[str, Any] | None = None,
    publisher: KafkaEventPublisher | None = None,
) -> Evidence:
    """Persist an ``Evidence`` row + per-evidence audit + progress event.

    Pre-uploaded variant of :func:`create_evidencia`: the caller has already
    run ``fazer_upload_evidencia`` (or equivalent) and is handing us the
    storage / hash / TSA fields directly. ETL ``load`` (#147) uses this
    because ``extract`` already uploaded; double-uploading would corrupt
    the bytes-to-hash invariant of #69.

    Audit attribution mirrors :func:`src.audit.service.record_audit`:

    - ``actor`` (e.g. ``"system:etl"``) wins when explicitly set
    - else ``f"user:{user_id}"`` when ``user_id`` is given
    - else ``"anonymous"``

    The ``evidence_id`` FK column on ``audit_logs`` (added by migration
    0009 / #75) is always set so :func:`src.audit.service.get_history_by_evidence`
    can find this row — that's the gap #152 closes.
    """
    evidence = Evidence(
        search_id=search_id,
        collected_by=user_id,
        source=source,
        source_url=source_url,
        content_type=content_type,
        storage_path=storage_path,
        sha256=sha256,
        tsa_token=tsa_token,
        tsa_cert_serial=tsa_cert_serial,
        tsa_cert_issuer=tsa_cert_issuer,
        tsa_cert_not_after=tsa_cert_not_after,
        tsa_url_used=tsa_url_used,
        read_only=True,
    )
    db.add(evidence)
    db.flush()

    details: dict[str, Any] = {
        "search_id": search_id,
        "size_bytes": size_bytes,
        "sha256": sha256,
    }
    if extra_details:
        details.update(extra_details)

    record_audit(
        db,
        action="evidence.create",
        target_table="evidences",
        target_id=evidence.id,
        evidence_id=evidence.id,
        actor=actor,
        user_id=user_id,
        ip=None,
        user_agent=None,
        details=details,
    )

    # Progress event so any UI subscribed to the dossier lifecycle can
    # show "evidence captured" without waiting for the dossier itself.
    publish_event(
        publisher,
        event_type=EventType.DOSSIER_GENERATION_PROGRESS,
        search_id=search_id,
        user_id=user_id,
        details={
            "stage": "evidence_captured",
            "evidence_id": evidence.id,
            "sha256": sha256,
            "size_bytes": size_bytes,
        },
    )
    return evidence


def create_evidencia(
    db: Session,
    id_resultado: int,
    id_coletado_por: int,
    arquivo_bytes: bytes,
    metadados: dict[str, Any],
    *,
    publisher: KafkaEventPublisher | None = None,
) -> Evidence:
    """Capture a binary anchor as an ``Evidence`` row.

    Order of operations is critical for chain-of-custody:

    1. Look up the ``CollectionResult`` to find the ``search_id`` we belong to.
       (No FK from ``Evidence`` to ``CollectionResult`` exists yet — Evidence
       links directly to ``Search``. We trust the resultado linkage to derive
       it.)
    2. Validate ``metadados`` carries every NOT NULL column the ORM needs.
    3. Hand the bytes to ``fazer_upload_evidencia`` which (per #69) computes
       SHA-256 BEFORE upload, calls the TSA via
       ``src.icp.timestamp_signature``, and applies Object Lock COMPLIANCE.
       It returns ``{caminho_storage, hash, tsa_token, tsa_cert_*}``.
    4. Hand off to :func:`persist_evidencia` for the row + audit + event.

    A failure after step 3 (upload succeeded) but before step 4 leaves an
    orphan blob in MinIO; #69's ``verify_evidence`` endpoint surfaces those
    on retrieval.
    """
    resultado = db.get(CollectionResult, id_resultado)
    if resultado is None:
        raise EvidenceError(f"collection_results id={id_resultado} not found")

    missing = [k for k in _REQUIRED_EVIDENCE_METADATA if k not in metadados]
    if missing:
        raise EvidenceError(f"metadados missing required keys: {missing}")

    upload = fazer_upload_evidencia(
        resultado.search_id,
        metadados["nome_arquivo"],
        arquivo_bytes,
    )

    return persist_evidencia(
        db,
        search_id=resultado.search_id,
        source=metadados["source"],
        source_url=metadados["source_url"],
        content_type=metadados["content_type"],
        storage_path=upload["caminho_storage"],
        sha256=upload["hash"],
        tsa_token=upload["tsa_token"],
        tsa_cert_serial=upload.get("tsa_cert_serial"),
        tsa_cert_issuer=upload.get("tsa_cert_issuer"),
        tsa_cert_not_after=upload.get("tsa_cert_not_after"),
        tsa_url_used=upload.get("tsa_url_used"),
        size_bytes=len(arquivo_bytes),
        user_id=id_coletado_por,
        extra_details={"resultado_id": id_resultado},
        publisher=publisher,
    )


def update_status_evidencia(
    db: Session,
    id_evidencia: int,
    novo_status: str,
) -> Evidence:
    """Transition an evidence row's logical state.

    Writes ``verification_status`` on the row (added in #69's PR B). The
    Portuguese label is preserved in the audit log so the verification
    endpoint can replay the human-readable timeline.

    Storage is intentionally not touched — once the bytes are in the WORM
    bucket they stay there for the retention window regardless of the row's
    logical state.
    """
    if novo_status not in _EVIDENCE_STATUS_TO_VERIFICATION:
        raise EvidenceError(f"novo_status={novo_status!r} not in {sorted(_EVIDENCE_STATUS_TO_VERIFICATION)}")

    evidence = db.get(Evidence, id_evidencia)
    if evidence is None:
        raise UnknownEvidenceError(f"evidences id={id_evidencia} not found")

    previous_verification_status = evidence.verification_status
    evidence.verification_status = _EVIDENCE_STATUS_TO_VERIFICATION[novo_status]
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
            "verification_status_from": previous_verification_status,
            "verification_status_to": evidence.verification_status,
        },
    )
    return evidence
