"""LGPD data-export service — issue #92.

Manages the lifecycle of an LGPD export packet (zip of evidences + dossiers
matching a request). Heavy assembly runs out-of-process — this service only
records the *intent* and the result. Function names retain the Portuguese
form the issue spec mandates.

State machine::

    [solicitar_exportacao]
            │
            ▼
       processing ──[concluir_exportacao]──▶ completed
            │
            └─────[registrar_erro_exportacao]──▶ failed

The terminal states (``completed`` | ``failed``) are absorbing: a second
attempt to transition raises :class:`InvalidExportTransitionError` so a
worker that retries after a flush failure cannot accidentally overwrite the
chain-of-custody fields (``file_hash``, ``storage_path``, ``error``).

Portuguese ↔ English mapping (mirrors migration 0007_lifecycle_tables):

    EXPORTACAO_DADOS -> data_exports
      idSolicitante  -> requested_by         (FK users.id)
      idTitular      -> subject_id           (FK persons.id, nullable)
      escopoJSON     -> scope                (JSONB / SQLAlchemy JSON)
      caminhoStorage -> storage_path
      hashArquivo    -> file_hash
      geradoEm       -> generated_at
      <new>          -> error                (added by migration 0018, this PR)

Architectural note from the issue: ``solicitar_exportacao`` only records the
request — dispatching the actual zipping job to a worker (Celery / future)
is **out of scope**. A follow-up issue will wire that hand-off; this service
is the persistence-only ground truth.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog

from database.models import DataExport

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = structlog.get_logger(__name__)


_STATUS_PROCESSING = "processing"
_STATUS_COMPLETED = "completed"
_STATUS_FAILED = "failed"


class ExportacaoServiceError(ValueError):
    """Base for export-service domain errors."""


class ExportNotFoundError(ExportacaoServiceError):
    """Raised when ``id_exportacao`` does not match any row."""


class InvalidExportTransitionError(ExportacaoServiceError):
    """Raised when a state transition violates the absorbing-terminal rule."""


def solicitar_exportacao(
    db: Session,
    *,
    id_solicitante: int,
    id_titular: int | None = None,
    escopo: dict[str, Any] | None = None,
) -> DataExport:
    """Register a new export request in ``data_exports`` and return the row.

    Sets ``status='processing'`` immediately — the conceptual ``pending``
    state is meaningful only on dispatch logs (cf. notifications), whereas
    here the request lifecycle starts the moment the row exists. The worker
    that actually builds the zip will later flip the status via
    :func:`concluir_exportacao` / :func:`registrar_erro_exportacao`.

    The row is flushed but not committed — caller owns ``commit()``.
    """
    row = DataExport(
        requested_by=id_solicitante,
        subject_id=id_titular,
        scope=dict(escopo or {}),
        status=_STATUS_PROCESSING,
    )
    db.add(row)
    db.flush()
    logger.info(
        "data_export.requested",
        export_id=row.id,
        requested_by=id_solicitante,
        subject_id=id_titular,
    )
    return row


def concluir_exportacao(
    db: Session,
    id_exportacao: int,
    *,
    caminho_storage: str,
    hash_arquivo: str,
) -> DataExport:
    """Mark the export as finished after the worker uploaded the zip.

    Records the storage path, the SHA-256 of the file (chain-of-custody
    anchor), and stamps ``generated_at``. Refuses to run on a row that has
    already left ``processing`` — that protects against a duplicate-delivery
    bug overwriting an immutable success record.
    """
    row = _load_or_404(db, id_exportacao)
    if row.status != _STATUS_PROCESSING:
        raise InvalidExportTransitionError(f"data_export.invalid_transition:{row.status}->{_STATUS_COMPLETED}")

    row.status = _STATUS_COMPLETED
    row.storage_path = caminho_storage
    row.file_hash = hash_arquivo
    row.generated_at = datetime.now(UTC)
    db.flush()
    logger.info(
        "data_export.completed",
        export_id=row.id,
        storage_path=caminho_storage,
        file_hash=hash_arquivo,
    )
    return row


def registrar_erro_exportacao(db: Session, id_exportacao: int, erro: str) -> DataExport:
    """Mark the export as failed and persist the error message.

    Same absorbing-terminal rule as :func:`concluir_exportacao`: a row
    already in a terminal state (``completed`` | ``failed``) refuses the
    transition. The error string lands in the dedicated ``error`` column
    added by migration 0018 — *not* embedded in ``scope``, which is reserved
    for the original request payload.
    """
    row = _load_or_404(db, id_exportacao)
    if row.status != _STATUS_PROCESSING:
        raise InvalidExportTransitionError(f"data_export.invalid_transition:{row.status}->{_STATUS_FAILED}")

    row.status = _STATUS_FAILED
    row.error = erro
    db.flush()
    logger.info("data_export.failed", export_id=row.id, error=erro)
    return row


def _load_or_404(db: Session, id_exportacao: int) -> DataExport:
    row = db.get(DataExport, id_exportacao)
    if row is None:
        raise ExportNotFoundError(f"data_export.not_found:{id_exportacao}")
    return row
