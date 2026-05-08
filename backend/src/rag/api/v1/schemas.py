"""Shared Pydantic response models for the RAG API layer.

Avoids duplicating the same model across multiple endpoint modules.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LLMExplanation(BaseModel):
    status: str
    generated_by: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    is_ai_generated: bool = True
    text: str
    source_chunk_ids: list[str] = Field(default_factory=list)
    source_attribution: dict[str, Any] | None = None
    error: str | None = None


class TimelineEvent(BaseModel):
    event_id: str
    data: str | None = None
    fonte: str | None = None
    source_id: str | None = None
    source_type: str | None = None
    url: str | None = None
    titulo: str | None = None
    descricao: str
    chunk_ids: list[str] = Field(default_factory=list)
    trechos: list[str] = Field(default_factory=list)
    entidades: list[dict[str, Any]] = Field(default_factory=list)
