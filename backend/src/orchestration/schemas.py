"""Pydantic schemas for the orchestration HTTP layer — issue #21."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CriterionInput(BaseModel):
    """One structured criterion attached to a search.

    Mirrors the shape ``investigacao.create_busca`` expects for its
    ``criterios`` parameter — the orchestrator forwards these unchanged
    so the service-layer validators (#72) stay the source of truth.
    """

    model_config = ConfigDict(extra="forbid")

    criterion_type: str = Field(min_length=1, max_length=32)
    criterion_value: str = Field(min_length=1)


class CreateSearchRequest(BaseModel):
    """Request body for ``POST /api/searches``.

    CPF + inquiry-number are validated at the service boundary
    (:mod:`src.orchestration.validators`) rather than here — that keeps
    the error messages domain-specific (``InvalidCPFError`` etc.)
    instead of generic Pydantic validation errors. The router catches
    the typed exceptions and translates them into 422s.

    Per issues #14 / #63 / #64 the investigator workflow accepts any
    combination of {CPF, name, email, phone, alias} as long as **at
    least one** is filled and the inquiry-number is present. CPF is
    therefore optional at the schema layer; the at-least-one rule is
    enforced by :meth:`_at_least_one_search_term`.
    """

    model_config = ConfigDict(extra="forbid")

    cpf: str | None = Field(
        default=None,
        description=(
            "Subject's CPF; formatting (dots/dashes) is stripped. Optional when at least one criterion is provided."
        ),
    )
    inquiry_number: str = Field(
        description="Police inquiry number, PCDF format NNNN/AAAA (e.g. '1234/2026').",
    )
    criterios: list[CriterionInput] = Field(
        default_factory=list,
        description="Structured search criteria. Empty list is allowed only when ``cpf`` is set.",
    )

    @model_validator(mode="after")
    def _at_least_one_search_term(self) -> Self:
        """Reject requests where neither CPF nor any criterion is filled.

        Pydantic surfaces the ``ValueError`` as a 422 to the caller so
        the frontend can render a friendly inline message. Empty / blank
        CPF strings are treated as absent — otherwise a user who clears
        the field could submit without realising the form had stale
        whitespace.
        """
        has_cpf = bool(self.cpf and self.cpf.strip())
        has_criterion = any(c.criterion_value.strip() for c in self.criterios)
        if not has_cpf and not has_criterion:
            raise ValueError("at_least_one_search_term_required")
        return self


class SearchAcceptedResponse(BaseModel):
    """202-Accepted response shape for ``POST /api/searches``."""

    search_id: int
    status_url: str = Field(
        description="Polling endpoint for clients that can't subscribe to SSE.",
    )
    stream_url: str = Field(
        description="SSE endpoint that streams every event scoped to this search.",
    )
    in_flight: int | None = Field(
        default=None,
        description=(
            "Concurrent searches the caller currently has in flight. "
            "``None`` for uncapped roles (SUPERVISOR / ADMINISTRATOR)."
        ),
    )
    details: dict[str, Any] = Field(default_factory=dict)


class SearchListItemResponse(BaseModel):
    """One row in the paginated ``GET /api/searches`` envelope (#176)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    inquiry_number: str
    search_terms: list[str]
    status: str
    created_at: datetime
    created_by_agent_name: str
    dossier_id: int | None = Field(
        default=None,
        description=(
            "If the search has produced a dossier, the dossier's id. "
            "The frontend uses this to render a deep-link to /dossiers/{id}."
        ),
    )


class SearchListResponse(BaseModel):
    """Paginated envelope for ``GET /api/searches``. Mirrors the dossier
    list envelope so the frontend's ``mapRealListEnvelope`` shape is
    consistent across resource lists."""

    items: list[SearchListItemResponse]
    total: int
    page: int
    page_size: int
