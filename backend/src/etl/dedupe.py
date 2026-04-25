"""Person deduplication — scoped to a single search_id.

# TODO(issue-#54): extend matching scope beyond single search_id (cross-search global dedup graph).
"""

from __future__ import annotations

from typing import Any

from rapidfuzz import fuzz

from src.config import get_etl_rules
from src.etl.normalize import name_dedup_key


def _match_score(a_key: str, b_key: str) -> int:
    if not a_key or not b_key:
        return 0
    # token_set_ratio tolerates extra tokens ("joão da silva" vs "joão silva")
    # better than token_sort_ratio, which penalizes the missing particle.
    return int(fuzz.token_set_ratio(a_key, b_key))


def is_same_person(candidate: dict[str, Any], existing: dict[str, Any]) -> bool:
    """True when candidate should merge into existing.

    Match on (a) exact phone overlap, OR (b) name similarity ≥ threshold.
    """
    rules = get_etl_rules().dedup

    if rules.phone_exact_match:
        cand_phones = set(candidate.get("phones", []))
        ex_phones = set(existing.get("phones", []))
        if cand_phones and ex_phones and cand_phones & ex_phones:
            return True

    cand_key = candidate.get("name_dedup_key") or name_dedup_key(candidate.get("full_name", ""))
    ex_key = existing.get("name_dedup_key") or name_dedup_key(existing.get("full_name", ""))
    return _match_score(cand_key, ex_key) >= rules.name_similarity_threshold


def merge_persons(existing: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Fold candidate into existing: union list-valued fields, keep longest name."""
    merged = dict(existing)

    ex_name = existing.get("full_name", "")
    cand_name = candidate.get("full_name", "")
    if len(cand_name) > len(ex_name):
        merged["full_name"] = cand_name
        merged["name_dedup_key"] = name_dedup_key(cand_name)
    merged["aliases"] = _union(existing.get("aliases", []), [cand_name] if cand_name else [])
    if ex_name and ex_name != merged["full_name"]:
        merged["aliases"] = _union(merged["aliases"], [ex_name])

    for key in ("phones", "emails", "addresses"):
        merged[key] = _union(existing.get(key, []), candidate.get(key, []))

    merged["extras"] = {**existing.get("extras", {}), **candidate.get("extras", {})}

    return merged


def dedupe_within_batch(persons: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse duplicates inside a single ETL run's list before load."""
    out: list[dict[str, Any]] = []
    for cand in persons:
        matched = False
        for idx, ex in enumerate(out):
            if is_same_person(cand, ex):
                out[idx] = merge_persons(ex, cand)
                matched = True
                break
        if not matched:
            out.append(cand)
    return out


def _union(a: list, b: list) -> list:
    seen: dict[Any, None] = {}
    for item in (*a, *b):
        if item not in seen:
            seen[item] = None
    return list(seen.keys())
