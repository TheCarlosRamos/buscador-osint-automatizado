"""Resolve human-readable investigation target names for dossier LLM summaries."""

from __future__ import annotations

from typing import Any

_NAME_CRITERION_TYPES = frozenset({"name", "nome", "fullname"})
_INVALID_DISPLAY_NAMES = frozenset({"", "*"})


def resolve_investigation_display_name(
    *,
    criteria: list[dict[str, Any]] | None = None,
    persons: list[dict[str, Any]] | None = None,
    legacy_query: str | None = None,
) -> str | None:
    """Return the display name of the investigation target for LLM summaries.

    Priority: structured name criterion → legacy ``name=`` in query → highest-confidence person.
    Does not use CPF/email/phone as display names (LGPD minimization).
    """
    for criterion in criteria or []:
        criterion_type = str(criterion.get("criterion_type") or "").strip().lower()
        if criterion_type not in _NAME_CRITERION_TYPES:
            continue
        value = _normalize_display_name(criterion.get("criterion_value"))
        if value:
            return value

    from_legacy = _name_from_legacy_query(legacy_query)
    if from_legacy:
        return from_legacy

    return _name_from_persons(persons)


def _name_from_legacy_query(legacy_query: str | None) -> str | None:
    if not legacy_query:
        return None
    normalized_query = legacy_query.strip()
    if normalized_query in _INVALID_DISPLAY_NAMES:
        return None

    for part in normalized_query.split("|"):
        segment = part.strip()
        if "=" not in segment:
            continue
        key, _, raw_value = segment.partition("=")
        if key.strip().lower() not in _NAME_CRITERION_TYPES:
            continue
        value = _normalize_display_name(raw_value)
        if value:
            return value

    if "=" not in normalized_query:
        return normalized_query
    return None


def _name_from_persons(persons: list[dict[str, Any]] | None) -> str | None:
    if not persons:
        return None

    def _confidence(person: dict[str, Any]) -> float:
        try:
            return float(person.get("confidence_score") or 0.0)
        except (TypeError, ValueError):
            return 0.0

    ranked = sorted(persons, key=_confidence, reverse=True)
    for person in ranked:
        full_name = _normalize_display_name(person.get("full_name_normalized"))
        if full_name:
            return full_name
        first = _normalize_display_name(person.get("first_name"))
        surname = _normalize_display_name(person.get("surname"))
        combined = " ".join(part for part in (first, surname) if part).strip()
        if combined:
            return combined
    return None


def _normalize_display_name(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    if normalized in _INVALID_DISPLAY_NAMES:
        return None
    return normalized
