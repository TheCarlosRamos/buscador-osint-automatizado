"""Regex-based entity extraction — MVP.

# TODO(issue-#53): upgrade from regex to spaCy NER (pt_core_news_sm) for person/org/location extraction.
"""

from __future__ import annotations

import re
from typing import Any

from src.etl.normalize import normalize_cpf, normalize_email, normalize_phone

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Permissive: any digit run with ≥8 digits including common phone separators.
# False positives are filtered out by `normalize_phone` (phonenumbers validates).
_PHONE_RE = re.compile(r"\+?\d[\d\s().\-]{8,}\d")
_CPF_RE = re.compile(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}")
_CNPJ_RE = re.compile(r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}")
_URL_RE = re.compile(r"https?://[^\s<>\"']+")
_DATE_RE = re.compile(r"\b\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}\b")


def _scan(text: str) -> dict[str, list[str]]:
    return {
        "emails": _EMAIL_RE.findall(text),
        "phones": _PHONE_RE.findall(text),
        "cpfs": _CPF_RE.findall(text),
        "cnpjs": _CNPJ_RE.findall(text),
        "urls": _URL_RE.findall(text),
        "dates": _DATE_RE.findall(text),
    }


def _walk_strings(obj: Any) -> list[str]:
    """Yield every string inside a nested payload (dict/list/scalar)."""
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        out: list[str] = []
        for v in obj.values():
            out.extend(_walk_strings(v))
        return out
    if isinstance(obj, list):
        out = []
        for v in obj:
            out.extend(_walk_strings(v))
        return out
    return []


def extract_entities(raw_payload: dict[str, Any]) -> dict[str, list[str]]:
    """Scan every string in the payload, normalize, dedupe, return lists."""
    buckets: dict[str, set[str]] = {
        "emails": set(),
        "phones": set(),
        "cpfs": set(),
        "cnpjs": set(),
        "urls": set(),
        "dates": set(),
    }
    for text in _walk_strings(raw_payload):
        found = _scan(text)
        for email in found["emails"]:
            norm = normalize_email(email)
            if norm:
                buckets["emails"].add(norm)
        for phone in found["phones"]:
            norm = normalize_phone(phone)
            if norm:
                buckets["phones"].add(norm)
        for cpf in found["cpfs"]:
            norm = normalize_cpf(cpf)
            if norm:
                buckets["cpfs"].add(norm)
        for cnpj in found["cnpjs"]:
            buckets["cnpjs"].add(cnpj)
        buckets["urls"].update(found["urls"])
        buckets["dates"].update(found["dates"])

    return {k: sorted(v) for k, v in buckets.items()}
