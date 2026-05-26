"""Pydantic schemas for the dossier HTTP layer — issues #88, #65."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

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


class ReviseDossierRequest(BaseModel):
    """Request body for ``POST /api/searches/{search_id}/dossiers/{dossier_id}/revise``."""

    model_config = ConfigDict(extra="forbid")

    justification: str = Field(min_length=1, max_length=4000)
    excluded_evidence_ids: list[int] = Field(default_factory=list)
    excluded_result_ids: list[int] = Field(default_factory=list)


class ApproveDossierRequest(BaseModel):
    """Request body for ``POST /api/searches/{search_id}/dossiers/{dossier_id}/approve``."""

    model_config = ConfigDict(extra="forbid")

    notes: str = Field(default="", max_length=4000, description="Optional approval notes.")


class DossierApproveResponse(BaseModel):
    """200-response shape for a dossier approval."""

    search_id: int
    dossier_id: int
    approved_at: str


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


class DossierRevisionAcceptedResponse(BaseModel):
    """202-response shape for an accepted dossier revision request."""

    search_id: int
    dossier_id: int
    revised_from_dossier_id: int
    status_url: str
    stream_url: str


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


# Frontend-facing dossier status enum (matches ``DossierStatus`` in
# ``frontend/src/api/types.ts``). The backend ``Dossier.status`` column
# carries the wire-level lifecycle (``DRAFT`` | ``FINAL`` | ``REVOKED``);
# :func:`src.dossier.service.frontend_status` maps between the two.
DossierFrontendStatus = Literal["completed", "in_progress", "failed", "approved"]


class DossierListItemResponse(BaseModel):
    """One row in the paginated dossier list (#65)."""

    id: int
    search_id: int
    version_number: int | None = None
    is_latest_version: bool | None = None
    inquiry_number: str
    search_terms: list[str]
    status: DossierFrontendStatus
    classification: str
    sha256: str
    size_bytes: int
    created_at: datetime
    created_by_agent_name: str


class DossierListResponse(BaseModel):
    """Paginated envelope for ``GET /api/dossiers`` (#65).

    Mirrors the ``{items, total, page, page_size}`` shape the frontend
    already maps in :func:`mapRealListEnvelope` (``frontend/src/api/dossiers.ts``).
    Snake_case here, camelCase on the frontend after mapping.
    """

    items: list[DossierListItemResponse]
    total: int
    page: int
    page_size: int


class DossierEvidenceItemResponse(BaseModel):
    """Evidence anchor referenced by a dossier (#65 detail view).

    ``person_ids`` (#232) carries every Person id linked to this
    Evidence via the ``evidence_persons`` join table — populated by the
    ETL load stage for runs after #232 lands. Empty list for legacy
    rows (pre-#232) or scrapes that produced no persons. The frontend
    renderer uses this to group evidence under the persons it
    contributes to, beyond the single-valued ``Evidence.person_id``
    primary anchor (from #222).
    """

    id: int
    title: str = Field(description="Source label (e.g. 'DODF', 'Receita Federal').")
    sha256: str
    person_ids: list[int] = []


class DossierSourceItemResponse(BaseModel):
    """Per-source consultation status for a dossier (#65 detail view).

    Derived from ``CollectionResult`` rows joined to ``Source`` for the
    dossier's ``search_id``. Status is the consult-time outcome
    (``consolidated`` / ``failed`` / ``pending``), not the source's
    overall ``health_status``.
    """

    id: int
    name: str
    status: str


class DossierCollectionResultItemResponse(BaseModel):
    """Collection-result row available for dossier revision review."""

    id: int
    source_name: str
    status: str
    title: str
    subtitle: str | None = None
    summary_fields: list[dict] = Field(default_factory=list)
    raw_data: dict = Field(default_factory=dict)
    technical_data: dict = Field(default_factory=dict)
    person_ids: list[int] = Field(default_factory=list)
    collected_at: datetime | None = None


class DossierPersonItemResponse(BaseModel):
    """One person row carried by ``GET /api/dossiers/{id}`` (#220).

    Wire shape mirrors :func:`src.persons.service.list_persons_for_search_results`
    so the same backend helper feeds both this surface and the live
    ``GET /api/searches/{id}/results`` (#56). Frontend reuses
    ``PersonResult`` after a single snake→camel mapping pass.
    """

    id: int
    full_name_normalized: str
    first_name: str | None = None
    surname: str | None = None
    names_aliases: list[str]
    phones: list[str]
    emails: list[str]
    addresses: list[str]
    confidence_score: float
    # Defaults to ``[]`` so this schema validates whether or not #221
    # (which makes ``list_persons_for_search_results`` populate
    # ``sources``) has landed yet. Once both PRs merge the helper sets
    # the array unconditionally; before that the field is empty here
    # but the contract still holds for the consumer.
    sources: list[str] = []
    created_at: datetime


class DossierDetailResponse(BaseModel):
    """Detail view for ``GET /api/dossiers/{dossier_id}`` (#65, #220).

    Composed by joining ``Dossier`` with its ``Search``, ``Inquiry``,
    ``SearchCriterion``, ``User`` (the generating agent),
    ``Evidence`` (filtered to ``read_only=True``), per-source
    ``CollectionResult`` rows, and (#220) the ETL ``Person`` rows
    keyed off ``Dossier.search_id``.
    """

    id: int
    search_id: int
    version_number: int = 1
    is_latest_version: bool = True
    parent_dossier_id: int | None = None
    inquiry_number: str
    search_terms: list[str]
    status: DossierFrontendStatus
    classification: str
    sha256: str
    size_bytes: int
    created_at: datetime
    created_by_agent_name: str
    evidence_items: list[DossierEvidenceItemResponse]
    collection_results: list[DossierCollectionResultItemResponse] = Field(default_factory=list)
    sources: list[DossierSourceItemResponse]
    # Issue #220 — persons resolved by the ETL pipeline for the
    # dossier's parent search. Always present (empty when the search
    # never produced a Person row).
    persons: list[DossierPersonItemResponse]


class DossierVersionHistoryItemResponse(BaseModel):
    id: int
    search_id: int
    version_number: int
    status: DossierFrontendStatus
    is_latest_version: bool
    created_at: datetime
    created_by_agent_name: str
    sha256: str
    size_bytes: int
    parent_dossier_id: int | None = None
    revision_metadata: dict = Field(default_factory=dict)


class DossierVersionHistoryResponse(BaseModel):
    items: list[DossierVersionHistoryItemResponse]


class DossierDownloadResponse(BaseModel):
    """200-response shape for ``GET /api/dossiers/{dossier_id}/pdf`` (#154).

    The frontend follows ``download_url`` directly with the browser
    (``window.location.assign`` or anchor click) so the PDF bytes never
    flow through the FastAPI process — boto3's presigned URL hands the
    bytes from MinIO straight to the browser. ``expires_at`` lets the UI
    decide whether to re-request on user delay rather than serving a
    stale URL that 403s.
    """

    download_url: str
    expires_at: datetime
