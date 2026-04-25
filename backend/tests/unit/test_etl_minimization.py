"""Unit tests for LGPD minimization filter."""

from __future__ import annotations

from src.etl.minimize import minimize


def _person() -> dict:
    return {
        "full_name": "João da Silva",
        "name_dedup_key": "joao da silva",
        "phones": ["+5561987654321"],
        "emails": ["alice@example.com"],
        "addresses": ["QS 1"],
        "aliases": ["Joao"],
        "extras": {"cpfs": ["12345678909"]},
    }


def test_default_profile_keeps_allowlisted_fields() -> None:
    kept = minimize(_person(), profile="default")
    assert "full_name" in kept
    assert "phones" in kept
    assert "emails" in kept
    assert "addresses" in kept
    assert "aliases" in kept
    assert "extras" not in kept


def test_strict_profile_drops_everything_but_name() -> None:
    kept = minimize(_person(), profile="strict")
    assert set(kept.keys()) <= {"full_name", "name_dedup_key"}


def test_extended_profile_keeps_extras() -> None:
    kept = minimize(_person(), profile="extended")
    assert "extras" in kept
    assert kept["extras"] == {"cpfs": ["12345678909"]}


def test_unknown_profile_falls_back_to_default() -> None:
    kept = minimize(_person(), profile="does-not-exist")
    assert "full_name" in kept
    assert "extras" not in kept
