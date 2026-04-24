"""Unit tests for regex-based entity extraction."""

from __future__ import annotations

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


def test_dedupes_across_multiple_strings() -> None:
    payload = {"a": "alice@example.com", "b": "alice@example.com also"}
    found = extract_entities(payload)
    assert found["emails"] == ["alice@example.com"]
