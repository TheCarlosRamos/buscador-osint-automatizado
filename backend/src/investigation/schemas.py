"""Pydantic schemas for the investigacao HTTP layer — issue #216."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class InquiryListItemResponse(BaseModel):
    """One row in the paginated ``GET /api/inquiries`` envelope (#216)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    status: str
    created_at: datetime
    responsible_agent_name: str | None = Field(
        default=None,
        description=(
            "Display name of the user holding ``Inquiry.responsible_agent_id``. "
            "Null when the row was created implicitly via "
            ":mod:`src.orchestration.service.start_search` (issue #214) and no "
            "explicit responsible agent was assigned later."
        ),
    )
    deadline: date | None = None
    classification: str | None = None
    linked_search_count: int = Field(
        description="Total number of Search rows linked to this inquiry.",
    )


class InquiryListResponse(BaseModel):
    """Paginated envelope for ``GET /api/inquiries``. Mirrors the search /
    dossier list envelopes so the frontend's snake → camel mapper shape
    is consistent across resource lists."""

    items: list[InquiryListItemResponse]
    total: int
    page: int
    page_size: int
