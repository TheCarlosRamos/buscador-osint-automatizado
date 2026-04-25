"""Unit tests for name / phone / email / CPF normalization."""

from __future__ import annotations

import pytest

from src.etl.normalize import (
    name_dedup_key,
    normalize_cpf,
    normalize_email,
    normalize_name,
    normalize_phone,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("joão da silva", "João da Silva"),
        ("MARIA DOS SANTOS", "Maria dos Santos"),
        ("  pedro   e   paulo  ", "Pedro e Paulo"),
        ("ana beatriz do nascimento", "Ana Beatriz do Nascimento"),
        ("", ""),
    ],
)
def test_normalize_name_brazilian_conventions(raw: str, expected: str) -> None:
    assert normalize_name(raw) == expected


def test_name_dedup_key_strips_accents_and_case() -> None:
    assert name_dedup_key("João da Silva") == "joao da silva"
    assert name_dedup_key("  MARIA    ") == "maria"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("(61) 9 8765-4321", "+5561987654321"),
        ("+55 61 98765-4321", "+5561987654321"),
        ("61987654321", "+5561987654321"),
    ],
)
def test_normalize_phone_returns_e164(raw: str, expected: str) -> None:
    assert normalize_phone(raw) == expected


def test_normalize_phone_returns_none_for_garbage() -> None:
    assert normalize_phone("not a phone") is None
    assert normalize_phone("") is None


def test_normalize_email_lowercases_and_trims() -> None:
    assert normalize_email("  Alice@Example.COM ") == "alice@example.com"


@pytest.mark.parametrize("bad", ["", "notanemail", "@example.com", "alice@"])
def test_normalize_email_rejects_malformed(bad: str) -> None:
    assert normalize_email(bad) is None


def test_normalize_cpf_strips_to_digits() -> None:
    assert normalize_cpf("123.456.789-09") == "12345678909"


def test_normalize_cpf_rejects_wrong_length() -> None:
    assert normalize_cpf("123") is None
    assert normalize_cpf("") is None
