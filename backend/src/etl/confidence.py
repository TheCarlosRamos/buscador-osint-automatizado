"""Confidence scoring: source-weight × completeness.

score = source_weight × (filled_fields / total_fields) ** completeness_factor

Clamped to [0.0, 1.0].
"""

from __future__ import annotations

from typing import Any

from src.config import get_etl_rules

_SCORED_FIELDS = ("full_name", "phones", "emails", "addresses")


def compute_confidence(person: dict[str, Any], source: str) -> float:
    rules = get_etl_rules().confidence
    weight = rules.source_weights.get(source, rules.default_source_weight)

    filled = 0
    for field in _SCORED_FIELDS:
        value = person.get(field)
        if isinstance(value, str) and value:
            filled += 1
        elif isinstance(value, (list, dict)) and len(value) > 0:
            filled += 1
    completeness = filled / len(_SCORED_FIELDS)
    score = weight * (completeness ** rules.completeness_factor)
    return round(max(0.0, min(1.0, score)), 3)
