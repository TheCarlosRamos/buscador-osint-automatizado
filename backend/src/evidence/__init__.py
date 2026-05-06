"""Evidence verification + amendment chain — issue #69 PR B (closes #57).

Public surface for the read-side of the chain-of-custody flow:

- :func:`verify_evidence` — re-hashes the bytes in MinIO and compares
  against the stored ``Evidence.sha256``, persisting the verdict on
  ``Evidence.verification_status``.
- :func:`amend_evidence` — creates a NEW evidence row whose
  ``parent_evidence_id`` points at the original; the original is never
  mutated.
- :data:`router` — FastAPI router exposing ``GET /api/evidence/{id}/verify``.
"""

from src.evidence.router import router
from src.evidence.service import (
    EvidenceServiceError,
    StorageReadError,
    UnknownEvidenceError,
    VerificationResult,
    amend_evidence,
    verify_evidence,
)

__all__ = [
    "EvidenceServiceError",
    "StorageReadError",
    "UnknownEvidenceError",
    "VerificationResult",
    "amend_evidence",
    "router",
    "verify_evidence",
]
