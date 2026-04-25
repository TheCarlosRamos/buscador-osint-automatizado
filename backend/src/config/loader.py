"""Load and validate ETL + LGPD minimization rules from JSON."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

_CONFIG_DIR = Path(__file__).parent


class _NormalizeNamesRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lowercase_particles: list[str]


class _NormalizePhonesRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default_region: str = Field(..., min_length=2, max_length=2)


class _DedupRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name_similarity_threshold: int = Field(..., ge=0, le=100)
    phone_exact_match: bool


class _ConfidenceRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_weights: dict[str, float]
    default_source_weight: float = Field(..., ge=0.0, le=1.0)
    completeness_factor: float = Field(..., gt=0.0)

    @field_validator("source_weights")
    @classmethod
    def _weights_in_range(cls, v: dict[str, float]) -> dict[str, float]:
        for source, w in v.items():
            if not 0.0 <= w <= 1.0:
                raise ValueError(f"source_weight[{source}] must be in [0.0, 1.0], got {w}")
        return v


class ETLRules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    normalize_names: _NormalizeNamesRule
    normalize_phones: _NormalizePhonesRule
    dedup: _DedupRule
    confidence: _ConfidenceRule


class MinimizationRules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allowlist: dict[str, list[str]]

    @field_validator("allowlist")
    @classmethod
    def _must_have_default(cls, v: dict[str, list[str]]) -> dict[str, list[str]]:
        if "default" not in v:
            raise ValueError("minimization_rules.allowlist must define 'default' profile")
        return v


def _load_json(name: str) -> dict[str, Any]:
    path = _CONFIG_DIR / name
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=1)
def get_etl_rules() -> ETLRules:
    return ETLRules(**_load_json("etl_rules.json"))


@lru_cache(maxsize=1)
def get_minimization_rules() -> MinimizationRules:
    return MinimizationRules(**_load_json("minimization_rules.json"))
