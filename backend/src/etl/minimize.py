"""LGPD data minimization — drop fields not in the active allowlist.

Profiles live in backend/src/config/minimization_rules.json. Each inquiry
carries a `minimization_profile` (default: "default"). Fields outside the
allowlist are dropped before the record hits Postgres.
"""

from __future__ import annotations

from typing import Any

from src.config import get_minimization_rules


def minimize(person: dict[str, Any], profile: str = "default") -> dict[str, Any]:
    rules = get_minimization_rules()
    allowlist = rules.allowlist.get(profile) or rules.allowlist["default"]

    kept = {k: v for k, v in person.items() if k in allowlist}

    if "full_name" in allowlist and "full_name" in person:
        kept["name_dedup_key"] = person.get("name_dedup_key", "")
    return kept
