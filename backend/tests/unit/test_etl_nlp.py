"""Unit tests for the spaCy NER loader (#53).

Uses a fake ``Language`` so the suite doesn't need ``pt_core_news_sm``
installed in CI's unit job; the integration of the real model is
validated separately by importing it in the package install step.
"""

from __future__ import annotations

import pytest

from src.etl import nlp as nlp_module
from src.etl.nlp import extract_named_entities, get_nlp, reset_cache_for_test


class _FakeEnt:
    def __init__(self, text: str, label: str) -> None:
        self.text = text
        self.label_ = label


class _FakeDoc:
    def __init__(self, ents: list[_FakeEnt]) -> None:
        self.ents = ents


class _FakeNlp:
    """Stub spaCy pipeline. Returns canned entities keyed by substring
    presence so a single fake covers every test case."""

    pipe_names: list[str] = ["ner"]
    call_count: int = 0

    def __call__(self, text: str) -> _FakeDoc:
        type(self).call_count += 1
        ents: list[_FakeEnt] = []
        if "João Silva" in text:
            ents.append(_FakeEnt("João Silva", "PER"))
        if "Petrobras" in text:
            ents.append(_FakeEnt("Petrobras", "ORG"))
        if "Brasília" in text:
            ents.append(_FakeEnt("Brasília", "LOC"))
        if "MISC" in text:  # exercise the unknown-label branch
            ents.append(_FakeEnt("ignored", "MISC"))
        return _FakeDoc(ents)


@pytest.fixture(autouse=True)
def _reset_cache():
    reset_cache_for_test(None)
    _FakeNlp.call_count = 0
    yield
    reset_cache_for_test(None)


@pytest.mark.unit
def test_extracts_persons_orgs_and_locations() -> None:
    reset_cache_for_test(_FakeNlp())
    out = extract_named_entities("João Silva trabalha na Petrobras em Brasília.")
    assert out == {
        "persons": ["João Silva"],
        "organizations": ["Petrobras"],
        "locations": ["Brasília"],
    }


@pytest.mark.unit
def test_unknown_labels_are_ignored() -> None:
    reset_cache_for_test(_FakeNlp())
    out = extract_named_entities("MISC noise only here")
    assert out == {"persons": [], "organizations": [], "locations": []}


@pytest.mark.unit
@pytest.mark.parametrize("garbage", ["", "   ", None, 42, [], {}])
def test_returns_empty_for_non_string_or_blank(garbage) -> None:
    reset_cache_for_test(_FakeNlp())
    out = extract_named_entities(garbage)  # type: ignore[arg-type]
    assert out == {"persons": [], "organizations": [], "locations": []}


@pytest.mark.unit
def test_warm_cache_loads_model_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """`get_nlp` is the warm cache the issue spec requires — repeat calls
    must reuse the loaded pipeline rather than re-invoking ``spacy.load``."""
    load_calls: list[str] = []

    class _FakeSpacyModule:
        @staticmethod
        def load(name: str) -> _FakeNlp:
            load_calls.append(name)
            return _FakeNlp()

    monkeypatch.setitem(__import__("sys").modules, "spacy", _FakeSpacyModule)
    reset_cache_for_test(None)

    first = get_nlp()
    second = get_nlp()
    third = get_nlp()
    assert first is second is third
    assert load_calls == ["pt_core_news_sm"]


@pytest.mark.unit
def test_load_failure_does_not_propagate() -> None:
    """If the model isn't installed, NER returns an empty result rather
    than crashing the ETL pipeline. The regex pass is the documented
    fallback."""

    def _raise(_text: str):  # pragma: no cover - never reached
        raise AssertionError("model should not be invoked")

    # Force ``get_nlp`` to raise by clearing the cache and stubbing the
    # spacy import to fail.
    reset_cache_for_test(None)
    import sys

    saved = sys.modules.get("spacy")

    class _BrokenSpacy:
        @staticmethod
        def load(_name: str):
            raise OSError("model not found")

    sys.modules["spacy"] = _BrokenSpacy  # type: ignore[assignment]
    try:
        out = extract_named_entities("João Silva trabalha na Petrobras em Brasília.")
    finally:
        if saved is not None:
            sys.modules["spacy"] = saved
        else:
            sys.modules.pop("spacy", None)

    assert out == {"persons": [], "organizations": [], "locations": []}


@pytest.mark.unit
def test_module_singleton_is_shared_across_callers() -> None:
    fake = _FakeNlp()
    reset_cache_for_test(fake)
    # ``get_nlp`` is the public accessor everyone goes through; bypass
    # via the module attribute to assert the cache is genuinely shared.
    assert get_nlp() is fake
    assert nlp_module._nlp is fake
