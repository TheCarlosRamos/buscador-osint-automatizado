"""Normalization for names, phones, emails, and Brazilian documents.

Structured name parsing lives in :mod:`src.etl.name_parsing` (issue
#55) — this module continues to handle the canonical full-name display
form, while the persons service consumes both the full name and the
structured components in parallel.
"""

from __future__ import annotations

import re

import phonenumbers
from unidecode import unidecode

from src.config import get_etl_rules

_SPACE_RE = re.compile(r"\s+")
_CPF_RE = re.compile(r"\D")


def normalize_name(raw: str) -> str:
    """Title-case with Brazilian particles kept lowercase.

    'joão DA silva' -> 'João da Silva'
    """
    if not raw:
        return ""
    particles = set(get_etl_rules().normalize_names.lowercase_particles)
    tokens = _SPACE_RE.sub(" ", raw.strip()).split(" ")
    out = []
    for idx, tok in enumerate(tokens):
        lower = tok.lower()
        if idx > 0 and lower in particles:
            out.append(lower)
        else:
            out.append(lower.capitalize())
    return " ".join(out)


def name_dedup_key(name: str) -> str:
    """Accent-stripped, lowercase, collapsed-whitespace key used for dedup lookups."""
    if not name:
        return ""
    return _SPACE_RE.sub(" ", unidecode(name).lower().strip())


def normalize_phone(raw: str, region: str | None = None) -> str | None:
    """Convert any loose phone string into E.164 (`+5561987654321`).

    Returns None for unparseable input — caller decides whether to drop or log.
    """
    if not raw:
        return None
    default_region = region or get_etl_rules().normalize_phones.default_region
    try:
        parsed = phonenumbers.parse(raw, default_region)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(parsed):
        return None
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def normalize_email(raw: str) -> str | None:
    """Lowercase + trim. Returns None if the string has no '@'."""
    if not raw:
        return None
    cleaned = raw.strip().lower()
    if "@" not in cleaned or cleaned.startswith("@") or cleaned.endswith("@"):
        return None
    return cleaned


def normalize_cpf(raw: str) -> str | None:
    """Strip non-digits. Returns digits-only CPF or None if length != 11."""
    if not raw:
        return None
    digits = _CPF_RE.sub("", raw)
    if len(digits) != 11:
        return None
    return digits
