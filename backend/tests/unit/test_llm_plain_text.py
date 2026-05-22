"""Tests for LLM Markdown normalization before PDF render."""

from __future__ import annotations

import pytest

from src.dossier.llm_plain_text import plain_text_from_llm_output


@pytest.mark.unit
class TestPlainTextFromLlmOutput:
    def test_strips_bold_markdown(self) -> None:
        raw = "**Resumo Executivo** O alvo principal é Lázaro."
        assert plain_text_from_llm_output(raw) == "Resumo Executivo O alvo principal é Lázaro."

    def test_strips_headers_and_bullets(self) -> None:
        raw = "## Coleta\n\n- item um\n- item dois"
        assert "Coleta" in plain_text_from_llm_output(raw)
        assert "**" not in plain_text_from_llm_output(raw)
        assert "##" not in plain_text_from_llm_output(raw)
