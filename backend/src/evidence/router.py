"""FastAPI evidence endpoints — issue #69 §4.

Mounted by :mod:`src.main`. Currently exposes a single endpoint, the
integrity-verification probe; further endpoints (download, list,
amendment-chain walk) belong in follow-up issues.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database.models import User
from src.auth.dependencies import get_db, require_role
from src.evidence.service import (
    StorageReadError,
    UnknownEvidenceError,
    VerificationResult,
    verify_evidence,
)

router = APIRouter(prefix="/api/evidence", tags=["evidence"])

# INVESTIGATOR can verify their own searches' evidence; SUPERVISOR /
# ADMINISTRATOR inherit the right via the role hierarchy. We do NOT
# expose this endpoint publicly — verification is an audit-trail
# operation, not a public integrity oracle.
_require_investigator = require_role("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR")


class VerificationResponse(BaseModel):
    """Response shape for ``GET /api/evidence/{id}/verify``."""

    evidence_id: int = Field(description="ID of the evidence row that was checked.")
    result: VerificationResult = Field(description="Either ``VALID`` or ``TAMPERED``.")
    verified_at: datetime = Field(description="Server time when verification completed.")


@router.get("/{evidence_id}/verify", response_model=VerificationResponse)
def verify_evidence_endpoint(
    request: Request,
    evidence_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(_require_investigator),
) -> VerificationResponse:
    """Re-hash an evidence's bytes and return the integrity verdict.

    Returns 200 with the verdict on success, 404 if the evidence id is
    unknown, 503 if MinIO is unreachable. Each call is recorded in the
    audit log under ``evidence.verify`` with both the stored and the
    recomputed hash so a forensic reviewer can replay the timeline. A
    progress event is also pushed to the SSE stream so any UI watching
    the dossier sees the latest verdict in real time (#18).
    """
    publisher = getattr(request.app.state, "kafka_publisher", None)
    try:
        verdict = verify_evidence(db, evidence_id, publisher=publisher)
    except UnknownEvidenceError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except StorageReadError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    return VerificationResponse(
        evidence_id=evidence_id,
        result=verdict,
        verified_at=datetime.now(UTC),
    )
