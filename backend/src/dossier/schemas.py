"""Pydantic schemas for the dossier HTTP layer — issue #88."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CreateDossierRequest(BaseModel):
    """Request body for ``POST /api/dossiers``.

    The endpoint accepts the lightweight metadata only — the heavy bytes are
    rendered server-side from the search's evidences (#17 owns the renderer;
    until that lands the dossier worker emits a placeholder PDF).
    """

    model_config = ConfigDict(extra="forbid")

    search_id: int = Field(description="Search whose evidences fuel the dossier.")
    classification: str = Field(
        min_length=1,
        max_length=32,
        description="Sigilo do dossie (PUBLIC | RESTRICTED | CONFIDENTIAL | SECRET or PT alias).",
    )


class DossierAcceptedResponse(BaseModel):
    """202-Accepted response shape for ``POST /api/dossiers``."""

    search_id: int
    status_url: str = Field(
        description=(
            "Polling endpoint for clients that can't subscribe to SSE. "
            "Returns the dossier row once the worker creates it; 404 in the "
            "interval between accept and create."
        ),
    )
    stream_url: str = Field(
        description="SSE endpoint that streams dossier lifecycle events for this search.",
    )


class DossierStatusResponse(BaseModel):
    """Polling fallback view for ``GET /api/dossiers/{search_id}/status``.

    Uses ``search_id`` as the lookup key (not ``dossier_id``) because the row
    does not exist between POST acceptance and worker completion — keying on
    ``search_id`` lets the client poll deterministically across both windows.
    Returns ``state="pending"`` while the dossier row hasn't been created
    yet, ``state="draft" | "final" | ...`` after the worker persists it.
    """

    search_id: int
    state: str = Field(
        description=(
            "``pending`` between POST accept and create_dossier flush; "
            "otherwise the value of ``Dossier.status`` (DRAFT | FINAL | REVOKED)."
        ),
    )
    dossier_id: int | None = Field(default=None, description="Set after the worker has created the row.")
    classification: str | None = None
    sha256: str | None = None
    created_at: datetime | None = None
