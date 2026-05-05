from collections.abc import Iterable

RULE_WEIGHTS = {
    "co_ocorrencia": 0.35,
    "contexto_comum": 0.2,
    "mesma_fonte": 0.1,
    "mesma_data": 0.1,
}


def calculate_link_score(rule_hits: Iterable[str]) -> float:
    """Aggregates deterministic rule hits into a capped confidence score."""
    unique_rule_hits = set(rule_hits)
    return min(sum(RULE_WEIGHTS.get(rule, 0.0) for rule in unique_rule_hits), 1.0)


def passes_threshold(score: float, threshold: float = 0.5) -> bool:
    return score >= threshold
