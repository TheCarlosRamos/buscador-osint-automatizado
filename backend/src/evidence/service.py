"""Evidence verification + amendment chain — issue #69 PR B (closes #57).

Two service-layer entry points:

- :func:`verify_evidence` answers "do the bytes on disk still match the
  hash we recorded at capture time?" — by re-fetching from MinIO,
  re-hashing, and persisting the verdict on ``Evidence.verification_status``.
  Audit-logged so a tampering event is permanently recorded.

- :func:`amend_evidence` is the only sanctioned path for adding a new
  document to a dossier post-capture. It creates a NEW :class:`Evidence`
  row (with its own SHA-256 + TSA token + Object Lock) and points its
  ``parent_evidence_id`` at the original. The original row's bytes,
  hash, and TSR stay immutable, satisfying #69 §5.

Pattern matches the rest of the service layer
(:mod:`src.audit.service`, :mod:`src.collection.service`,
:mod:`src.dossier.service`): module-level functions, sync ``Session``,
ORM returns, caller owns commit, audit-logged side effects.

Out of scope (#68 owns):
- TSR cryptographic verification against the TSA cert chain. The current
  implementation re-hashes the bytes only — sufficient for tampering
  detection, but a forged Evidence row written directly to the DB would
  still pass. Issue #68 (TSA re-timestamp + cert chain validation) closes
  that gap.
"""

from __future__ import annotations

import hashlib
from typing import Any, Literal

import structlog
from sqlalchemy.orm import Session
from storage.services import fazer_upload_evidencia, verify_and_get_evidencia

from database.models import Evidence
from src.audit import record_audit
from src.events import EventType, publish_event
from src.events.kafka import KafkaEventPublisher

logger = structlog.get_logger(__name__)


VerificationResult = Literal["VALID", "TAMPERED"]


# Required metadata keys for :func:`amend_evidence`. Mirror of the set in
# :mod:`src.collection.service` (the original capture path) so amendments
# carry the same forensic fields the original did.
_REQUIRED_AMEND_METADATA: tuple[str, ...] = (
    "source",
    "source_url",
    "content_type",
    "nome_arquivo",
)


class EvidenceServiceError(ValueError):
    """Base for service-level domain errors. Inherits ``ValueError`` so
    existing callers with broad ``except ValueError`` blocks keep working."""


class UnknownEvidenceError(EvidenceServiceError):
    """Raised when ``evidence_id`` does not match any row."""


class StorageReadError(EvidenceServiceError):
    """Raised when MinIO is unreachable or the object is missing.

    Distinct from a TAMPERED verdict: the bytes might be perfectly
    intact — we just couldn't read them. Surfaces as 503 at the API.
    """


def verify_evidence(
    db: Session,
    evidence_id: int,
    *,
    publisher: KafkaEventPublisher | None = None,
) -> VerificationResult:
    """Re-hash an evidence's bytes and compare with the stored SHA-256.

    Sequence of operations:

    1. Look up the row (404 if unknown).
    2. Fetch bytes via :func:`verify_and_get_evidencia` (503 on failure).
    3. Compute SHA-256 of the fetched bytes.
    4. Compare with ``Evidence.sha256``; pick the verdict.
    5. Persist the verdict on ``Evidence.verification_status``.
    6. Audit-log ``evidence.verify`` with both hashes for the trail.

    Returns ``"VALID"`` when the recomputed hash matches the stored hash;
    ``"TAMPERED"`` otherwise.
    """
    evidence = db.get(Evidence, evidence_id)
    if evidence is None:
        raise UnknownEvidenceError(f"evidences id={evidence_id} not found")

    try:
        bytes_on_disk = verify_and_get_evidencia(evidence.storage_path)
    except Exception as exc:
        logger.error(
            "evidence_storage_read_failed",
            evidence_id=evidence_id,
            storage_path=evidence.storage_path,
            error=str(exc),
        )
        raise StorageReadError(f"could not fetch evidence id={evidence_id} from storage: {exc}") from exc

    recomputed_sha = hashlib.sha256(bytes_on_disk).hexdigest()
    verdict: VerificationResult = "VALID" if recomputed_sha == evidence.sha256 else "TAMPERED"

    evidence.verification_status = verdict
    db.flush()

    record_audit(
        db,
        actor="system:evidence",
        action="evidence.verify",
        target_table="evidences",
        target_id=evidence.id,
        evidence_id=evidence.id,
        ip=None,
        user_agent=None,
        details={
            "verdict": verdict,
            "stored_sha256": evidence.sha256,
            "recomputed_sha256": recomputed_sha,
        },
    )

    if verdict == "TAMPERED":
        # Loud signal — a tampered row is a chain-of-custody incident
        # and the SIEM agent (#83) should pick this up.
        logger.warning(
            "evidence_tampered",
            evidence_id=evidence_id,
            stored_sha256=evidence.sha256,
            recomputed_sha256=recomputed_sha,
        )

    # Push the verdict onto the SSE stream so a dossier dashboard can
    # show the latest verification result without polling.
    publish_event(
        publisher,
        event_type=EventType.DOSSIER_GENERATION_PROGRESS,
        search_id=evidence.search_id,
        details={
            "stage": "evidence_verified",
            "evidence_id": evidence.id,
            "verdict": verdict,
        },
    )

    return verdict


def amend_evidence(
    db: Session,
    parent_evidence_id: int,
    id_coletado_por: int,
    arquivo_bytes: bytes,
    metadados: dict[str, Any],
) -> Evidence:
    """Append an amendment without mutating the original (#69 §5).

    Creates a NEW :class:`Evidence` row whose ``parent_evidence_id``
    points at the row identified by ``parent_evidence_id``. The new row
    gets its own SHA-256, TSA token, Object Lock retention, and storage
    path via :func:`fazer_upload_evidencia` — exactly as a fresh capture
    would. The amendment shares ``search_id`` (and inquiry, transitively)
    with its parent so a reviewer can assemble the full chain by walking
    ``parent_evidence_id`` backwards.

    Raises :class:`UnknownEvidenceError` if the parent doesn't exist;
    raises :class:`EvidenceServiceError` if metadata is missing. The
    parent row's columns (``sha256``, ``tsa_token``, ``read_only``, …)
    are never written to.
    """
    parent = db.get(Evidence, parent_evidence_id)
    if parent is None:
        raise UnknownEvidenceError(f"evidences id={parent_evidence_id} not found (cannot amend)")

    missing = [k for k in _REQUIRED_AMEND_METADATA if k not in metadados]
    if missing:
        raise EvidenceServiceError(f"metadados missing required keys: {missing}")

    upload = fazer_upload_evidencia(
        parent.search_id,
        metadados["nome_arquivo"],
        arquivo_bytes,
    )

    amendment = Evidence(
        search_id=parent.search_id,
        inquiry_id=parent.inquiry_id,
        collected_by=id_coletado_por,
        source=metadados["source"],
        source_url=metadados["source_url"],
        content_type=metadados["content_type"],
        storage_path=upload["caminho_storage"],
        sha256=upload["hash"],
        tsa_token=upload["tsa_token"],
        read_only=True,
        parent_evidence_id=parent.id,
    )
    db.add(amendment)
    db.flush()

    record_audit(
        db,
        action="evidence.amend",
        target_table="evidences",
        target_id=amendment.id,
        evidence_id=amendment.id,
        user_id=id_coletado_por,
        ip=None,
        user_agent=None,
        details={
            "parent_evidence_id": parent.id,
            "search_id": parent.search_id,
            "size_bytes": len(arquivo_bytes),
            "sha256": upload["hash"],
        },
    )
    return amendment
