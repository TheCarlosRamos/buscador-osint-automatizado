"""Unit tests for confidence scoring."""

from __future__ import annotations

from src.etl.confidence import compute_confidence


def test_score_is_zero_for_empty_person() -> None:
    assert compute_confidence({}, "facebook") == 0.0


def test_full_person_from_high_trust_source_scores_high() -> None:
    person = {
        "full_name": "João da Silva",
        "phones": ["+5561987654321"],
        "emails": ["alice@example.com"],
        "addresses": ["QS 1"],
    }
    score = compute_confidence(person, "dodf")
    assert score > 0.9


def test_unknown_source_uses_default_weight() -> None:
    person = {
        "full_name": "x",
        "phones": ["+5561987654321"],
        "emails": ["a@b.co"],
        "addresses": ["y"],
    }
    # dodf=1.0 has an explicit weight distinct from default (0.5).
    known_high = compute_confidence(person, "dodf")
    unknown = compute_confidence(person, "totally-unknown-source")
    assert known_high > unknown
    assert 0.0 <= unknown <= 1.0


def test_score_is_bounded_to_unit_interval() -> None:
    person = {
        "full_name": "x",
        "phones": ["+5561987654321"],
        "emails": ["a@b.co"],
        "addresses": ["y"],
    }
    for source in ("dodf", "mock", "unknown"):
        score = compute_confidence(person, source)
        assert 0.0 <= score <= 1.0
