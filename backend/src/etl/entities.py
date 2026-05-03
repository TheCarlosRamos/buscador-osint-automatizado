"""Regex + spaCy entity extraction — issues #19 (regex MVP), #53 (NER).

The ETL ``transform_entities`` task runs this over every string inside
the scrape payload. Two passes:

1. **Regex** — fast, deterministic, no model load. Picks out the
   structured identifiers (emails, phones, CPFs, CNPJs, URLs, dates).
   The regex pass is the fallback the spec mandates ("keep regex as
   fallback") — if spaCy fails, the structured extraction still ships.

2. **spaCy NER** — additive enrichment. Surfaces unstructured
   entities (people / organizations / locations) the regex can't
   reach, populated under the new keys ``persons`` / ``organizations``
   / ``locations``. spaCy errors don't crash the task — the helper
   returns empty lists.
"""

from __future__ import annotations

import re
from typing import Any

from src.etl.nlp import extract_named_entities
from src.etl.normalize import normalize_cpf, normalize_email, normalize_phone

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Permissive: any digit run with ≥8 digits including common phone separators.
# False positives are filtered out by `normalize_phone` (phonenumbers validates).
_PHONE_RE = re.compile(r"\+?\d[\d\s().\-]{8,}\d")
_CPF_RE = re.compile(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}")
_CNPJ_RE = re.compile(r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}")
_URL_RE = re.compile(r"https?://[^\s<>\"']+")
_DATE_RE = re.compile(r"\b\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}\b")


# Buckets the extractor returns. Keys are stable — every consumer in
# the ETL pipeline relies on them. New keys (persons / organizations /
# locations) come from the spaCy pass; the original six come from the
# regex pass.
_BUCKET_KEYS: tuple[str, ...] = (
    "emails",
    "phones",
    "cpfs",
    "cnpjs",
    "urls",
    "dates",
    "persons",
    "organizations",
    "locations",
)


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
    """Scan every string in the payload, normalise, dedupe, return lists.

    Returns nine keyed buckets: the six regex outputs (emails / phones /
    cpfs / cnpjs / urls / dates) plus the three spaCy-NER outputs
    (persons / organizations / locations). Empty lists are always
    returned for keys that don't fire, so the ETL pipeline can rely on
    the shape unconditionally.
    """
    buckets: dict[str, set[str]] = {key: set() for key in _BUCKET_KEYS}
    for text in _walk_strings(raw_payload):
        # Regex pass.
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

        # spaCy enrichment pass — additive on top of the regex output.
        # Errors are swallowed inside extract_named_entities so a model
        # load failure doesn't cascade through the pipeline.
        ner = extract_named_entities(text)
        buckets["persons"].update(ner.get("persons", []))
        buckets["organizations"].update(ner.get("organizations", []))
        buckets["locations"].update(ner.get("locations", []))

    return {k: sorted(v) for k, v in buckets.items()}
