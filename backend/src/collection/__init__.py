"""Collection + evidence service — issue #73.

Public surface for the OSINT capture pipeline:

- Raw scrape JSON lands in ``temporary_collection_results`` via
  :func:`save_resultado_temporario`.
- Failed scrapes update attempts / last_error via
  :func:`registrar_falha_coleta`.
- A successful temporary row is promoted to ``collection_results`` (the
  durable, chain-of-custody-eligible counterpart) via
  :func:`consolidar_resultado`.
- Captured media bytes become an ``Evidence`` row whose binary lives in
  MinIO via :func:`create_evidencia` — sha256 is computed before upload
  so the hash on disk matches what's persisted in the DB.
- :func:`update_status_evidencia` toggles the read-only flag on an
  evidence row without touching the binary in object storage.
"""

from src.collection.service import (
    ColetaError,
    EvidenceError,
    UnknownEvidenceError,
    UnknownTemporaryResultError,
    consolidar_resultado,
    create_evidencia,
    registrar_falha_coleta,
    save_resultado_temporario,
    update_status_evidencia,
)

__all__ = [
    "ColetaError",
    "EvidenceError",
    "UnknownEvidenceError",
    "UnknownTemporaryResultError",
    "consolidar_resultado",
    "create_evidencia",
    "registrar_falha_coleta",
    "save_resultado_temporario",
    "update_status_evidencia",
]
