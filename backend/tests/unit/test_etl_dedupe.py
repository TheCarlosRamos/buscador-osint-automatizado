"""Unit tests for in-batch person deduplication."""

from __future__ import annotations

from src.etl.dedupe import dedupe_within_batch, is_same_person, merge_persons


def _person(name: str, phones: list[str] | None = None) -> dict:
    from src.etl.normalize import name_dedup_key

    return {
        "full_name": name,
        "name_dedup_key": name_dedup_key(name),
        "aliases": [],
        "phones": phones or [],
        "emails": [],
        "addresses": [],
        "extras": {},
    }


def test_same_person_matched_by_similar_name() -> None:
    a = _person("João da Silva")
    b = _person("Joao Silva")
    assert is_same_person(a, b)


def test_same_person_matched_by_exact_phone() -> None:
    a = _person("Ana", ["+5561987654321"])
    b = _person("Bia", ["+5561987654321"])
    assert is_same_person(a, b)


def test_different_persons_are_not_merged() -> None:
    a = _person("Pedro Henrique")
    b = _person("Lucas Oliveira")
    assert not is_same_person(a, b)


def test_merge_unions_phones_and_emails() -> None:
    a = _person("Ana", ["+5561111111111"])
    a["emails"] = ["a@x.com"]
    b = _person("Ana Maria", ["+5562222222222"])
    b["emails"] = ["b@x.com"]
    merged = merge_persons(a, b)
    assert set(merged["phones"]) == {"+5561111111111", "+5562222222222"}
    assert set(merged["emails"]) == {"a@x.com", "b@x.com"}
    assert merged["full_name"] == "Ana Maria"
    assert "Ana" in merged["aliases"]


def test_batch_dedupe_collapses_duplicates() -> None:
    batch = [
        _person("João da Silva"),
        _person("Joao Silva"),
        _person("Maria Oliveira"),
    ]
    out = dedupe_within_batch(batch)
    assert len(out) == 2
