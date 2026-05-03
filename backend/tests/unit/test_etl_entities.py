"""Unit tests for regex-based entity extraction (#19) plus the spaCy
NER enrichment pass (#53).

The NER tests stub :func:`src.etl.nlp.extract_named_entities` so the
suite stays fast and doesn't depend on ``pt_core_news_sm`` being on
disk.
"""

from __future__ import annotations

import pytest

from src.etl import entities as entities_mod
from src.etl.entities import extract_entities


def test_extracts_email_phone_cpf_url_from_nested_payload() -> None:
    payload = {
        "bio": "Contato: alice@example.com, (61) 9 8765-4321",
        "notes": ["CPF 123.456.789-09", "ver https://example.test/"],
    }
    found = extract_entities(payload)
    assert "alice@example.com" in found["emails"]
    assert "+5561987654321" in found["phones"]
    assert "12345678909" in found["cpfs"]
    assert any("example.test" in u for u in found["urls"])


def test_returns_empty_buckets_for_empty_payload() -> None:
    found = extract_entities({})
    assert all(v == [] for v in found.values())
    # Shape: regex + NER keys are always present so callers can rely
    # on the dict shape unconditionally.
    for key in ("persons", "organizations", "locations"):
        assert key in found


def test_dedupes_across_multiple_strings() -> None:
    payload = {"a": "alice@example.com", "b": "alice@example.com also"}
    found = extract_entities(payload)
    assert found["emails"] == ["alice@example.com"]


@pytest.mark.unit
def test_ner_keys_are_populated_alongside_regex(monkeypatch: pytest.MonkeyPatch) -> None:
    """spaCy enrichment lands under persons/organizations/locations
    while the existing six regex buckets stay intact (#53)."""
    canned = {
        "João Silva trabalha na Petrobras em Brasília.": {
            "persons": ["João Silva"],
            "organizations": ["Petrobras"],
            "locations": ["Brasília"],
        },
    }

    def _fake(text: str) -> dict[str, list[str]]:
        return canned.get(text, {"persons": [], "organizations": [], "locations": []})

    monkeypatch.setattr(entities_mod, "extract_named_entities", _fake)

    payload = {
        "bio": "João Silva trabalha na Petrobras em Brasília.",
        "contact": "alice@example.com",
    }
    found = extract_entities(payload)
    assert found["persons"] == ["João Silva"]
    assert found["organizations"] == ["Petrobras"]
    assert found["locations"] == ["Brasília"]
    # Regex pass is unaffected.
    assert "alice@example.com" in found["emails"]


@pytest.mark.unit
def test_ner_dedupes_across_strings(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same entity surfaced by spaCy in two separate strings is
    folded into one bucket entry."""

    def _fake(text: str) -> dict[str, list[str]]:
        if "Petrobras" in text:
            return {"persons": [], "organizations": ["Petrobras"], "locations": []}
        return {"persons": [], "organizations": [], "locations": []}

    monkeypatch.setattr(entities_mod, "extract_named_entities", _fake)

    payload = {"a": "Petrobras anunciou", "b": "...da Petrobras hoje"}
    found = extract_entities(payload)
    assert found["organizations"] == ["Petrobras"]


@pytest.mark.unit
def test_ner_empty_result_keeps_regex_buckets_intact(monkeypatch: pytest.MonkeyPatch) -> None:
    """When spaCy yields nothing (model unavailable, empty doc) the
    regex pass still ships the structured fields the spec mandates."""

    def _empty(_text: str) -> dict[str, list[str]]:
        return {"persons": [], "organizations": [], "locations": []}

    monkeypatch.setattr(entities_mod, "extract_named_entities", _empty)

    payload = {"bio": "alice@example.com, +55 61 98765-4321"}
    found = extract_entities(payload)
    assert "alice@example.com" in found["emails"]
    assert "+5561987654321" in found["phones"]
    assert found["persons"] == []
    assert found["organizations"] == []
    assert found["locations"] == []
