from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from src.rag.services.ingestion.chunker import SOURCE_TYPE_BY_FONTE

_RAG_TEXT_KEYS: frozenset[str] = frozenset(
    {
        "title",
        "titulo",
        "name",
        "nome",
        "value",
        "snippet",
        "description",
        "descricao",
        "bio",
        "summary",
        "resumo",
        "text",
        "texto",
        "content",
        "raw_text",
        "username",
        "handle",
        "profile",
        "perfil",
        "author",
        "autor",
        "organization",
        "organizacao",
        "location",
        "local",
        "url",
        "link",
    }
)
_RAG_MAX_FIELD_TEXT = 2000
_SENSITIVE_FIELD_KEYS: frozenset[str] = frozenset({"cpf", "cpfs", "cnpj", "cnpjs"})
_SENSITIVE_INTENT_TYPES: frozenset[str] = frozenset({"CPF", "CNPJ"})

# Regex patterns for CPF and CNPJ in free-text, with or without formatting.
# CPF: 000.000.000-00 or 00000000000 (exactly 11 digits)
# CNPJ: 00.000.000/0000-00 or 00000000000000 (exactly 14 digits)
_CPF_PATTERN = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
_CPF_RAW_PATTERN = re.compile(r"(?<!\d)\d{11}(?!\d)")
_CNPJ_PATTERN = re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b")
_CNPJ_RAW_PATTERN = re.compile(r"(?<!\d)\d{14}(?!\d)")
_REDACTED = "[REDACTED]"


def rag_alvo_id(search_id: int) -> str:
    """Stable target identifier used by automated RAG collections."""
    return f"search_{search_id}"


def build_rag_scrap_from_etl_state(
    state: dict[str, Any],
    *,
    evidence_ids: list[int],
    person_ids: list[int],
) -> dict[str, Any] | None:
    """Build the internal RAG scrap from the post-ETL state.

    The RAG module expects scraper-like JSON. ETL already normalized and
    minimized the person list, so we combine that safe entity view with textual
    fields from the original scrape instead of asking the frontend to call a
    RAG endpoint manually.
    """
    search_id = int(state["search_id"])
    raw_payload = state.get("raw_payload") if isinstance(state.get("raw_payload"), dict) else {}
    persons = list(state.get("persons") or [])
    lines = _dedupe_keep_order(
        [
            *(_collect_rag_text_fields(raw_payload)),
            *(_person_lines_for_rag(persons)),
        ]
    )
    if not lines:
        return None

    text = "\n".join(lines)
    text = _scrub_sensitive_patterns(text)

    source = state.get("source") or "unknown"
    source_url = state.get("source_url") or ""
    key_material = json.dumps(
        {
            "search_id": search_id,
            "source": source,
            "source_url": source_url,
            "text": text,
        },
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    scrap_hash = hashlib.sha256(key_material.encode("utf-8")).hexdigest()[:16]
    scrap_id = f"etl_{search_id}_{scrap_hash}"
    return {
        "id": scrap_id,
        "scrap_id": scrap_id,
        "fonte": source,
        "source_type": SOURCE_TYPE_BY_FONTE.get(source, "etl_result"),
        "data": state.get("scraped_at"),
        "date": state.get("scraped_at"),
        "url": source_url,
        "source_url": source_url,
        "text": text,
        "search_id": search_id,
        "inquiry_id": state.get("inquiry_id"),
        "evidence_ids": evidence_ids,
        "person_ids": person_ids,
        "tags": ["etl", "rag_auto"],
    }


def _collect_rag_text_fields(value: Any, *, key: str | None = None) -> list[str]:
    """Extract text useful to RAG without dumping the entire raw payload.

    The ETL state still carries the original scraper JSON. RAG ingestion should
    run after minimization, so this helper only lifts known textual fields and
    leaves sensitive identifier-shaped keys (CPF/CNPJ/etc.) out unless they
    survived the minimized ``persons`` payload below.
    """
    if isinstance(value, dict):
        lines: list[str] = []
        intent_type = str(value.get("type") or value.get("criterion_type") or "").upper()
        for child_key, child_value in value.items():
            normalized_key = str(child_key).lower()
            if normalized_key in _SENSITIVE_FIELD_KEYS:
                continue
            if normalized_key == "value" and intent_type in _SENSITIVE_INTENT_TYPES:
                continue
            lines.extend(_collect_rag_text_fields(child_value, key=normalized_key))
        return lines

    if isinstance(value, list):
        lines = []
        for item in value:
            lines.extend(_collect_rag_text_fields(item, key=key))
        return lines

    if key not in _RAG_TEXT_KEYS or value in (None, ""):
        return []

    text = str(value).strip()
    if not text:
        return []
    if len(text) > _RAG_MAX_FIELD_TEXT:
        text = text[:_RAG_MAX_FIELD_TEXT]
    return [f"{key}: {text}"]


def _person_lines_for_rag(persons: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for person in persons:
        parts: list[str] = []
        full_name = person.get("full_name") or person.get("name")
        if full_name:
            parts.append(f"name={full_name}")
        aliases = person.get("aliases") or []
        if aliases:
            parts.append(f"aliases={', '.join(str(alias) for alias in aliases)}")
        phones = person.get("phones") or []
        if phones:
            parts.append(f"phones={', '.join(str(phone) for phone in phones)}")
        emails = person.get("emails") or []
        if emails:
            parts.append(f"emails={', '.join(str(email) for email in emails)}")
        addresses = person.get("addresses") or []
        if addresses:
            parts.append(f"addresses={', '.join(str(address) for address in addresses)}")
        extras = person.get("extras") or {}
        if extras:
            parts.append(f"extras={json.dumps(extras, ensure_ascii=False, sort_keys=True, default=str)}")
        if parts:
            lines.append("person: " + "; ".join(parts))
    return lines


def _dedupe_keep_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        deduped.append(value)
    return deduped


def _scrub_sensitive_patterns(text: str) -> str:
    """Redact CPF/CNPJ-shaped substrings from free-text fields.

    Applies after key-based filtering so that values like
    ``"Contato: CPF 123.456.789-00"`` in a ``text`` field are also sanitised.
    Both formatted (``123.456.789-00``) and raw (``12345678900``) forms
    are matched.

    Note: The raw 11/14-digit patterns (`_CPF_RAW_PATTERN` / `_CNPJ_RAW_PATTERN`)
    are aggressive and will yield false positives (e.g., 11-digit mobile numbers,
    ISBNs, internal IDs). We intentionally accept this over-redaction risk to
    prioritize LGPD compliance over RAG recall for pure numeric strings.
    """
    text = _CPF_PATTERN.sub(_REDACTED, text)
    text = _CNPJ_PATTERN.sub(_REDACTED, text)
    text = _CNPJ_RAW_PATTERN.sub(_REDACTED, text)
    text = _CPF_RAW_PATTERN.sub(_REDACTED, text)
    return text
