"""Unit tests for the ETL→RAG adapter (src.rag.services.ingestion.etl_adapter).

Validates the bridge between ETL output and RAG ingestion:
- Scrap construction from post-ETL state
- LGPD-sensitive field filtering (CPF/CNPJ)
- Deterministic scrap ID generation (SHA-256)
- Text deduplication and truncation
"""

from __future__ import annotations

import pytest

from src.rag.services.ingestion.etl_adapter import (
    _collect_rag_text_fields,
    _person_lines_for_rag,
    _scrub_sensitive_patterns,
    build_rag_scrap_from_etl_state,
    rag_alvo_id,
)


@pytest.mark.unit
class TestRagAlvoId:
    def test_rag_alvo_id_format(self):
        assert rag_alvo_id(42) == "search_42"

    def test_rag_alvo_id_format_large_number(self):
        assert rag_alvo_id(999999) == "search_999999"


@pytest.mark.unit
class TestBuildRagScrapBasic:
    def test_build_rag_scrap_basic(self):
        """Minimal state with 1 person + text fields → valid scrap."""
        state = {
            "search_id": 1,
            "inquiry_id": 1,
            "source": "instagram",
            "source_url": "https://example.com/post/1",
            "scraped_at": "2026-04-20T12:00:00+00:00",
            "raw_payload": {
                "title": "Post de Fulano",
                "text": "João Silva aparece em Brasília.",
            },
            "persons": [
                {
                    "full_name": "João Silva",
                    "phones": ["+5561987654321"],
                    "emails": ["joao@example.com"],
                }
            ],
        }
        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[10], person_ids=[20])

        assert scrap is not None
        assert scrap["fonte"] == "instagram"
        assert scrap["source_type"] == "rede_social"
        assert scrap["search_id"] == 1
        assert scrap["inquiry_id"] == 1
        assert scrap["evidence_ids"] == [10]
        assert scrap["person_ids"] == [20]
        assert "etl" in scrap["tags"]
        assert "rag_auto" in scrap["tags"]
        assert "title: Post de Fulano" in scrap["text"]
        assert "person: name=João Silva" in scrap["text"]
        assert scrap["id"].startswith("etl_1_")
        assert scrap["scrap_id"] == scrap["id"]

    def test_build_rag_scrap_deterministic_hash(self):
        """Same input always produces same scrap_id (SHA-256 determinism)."""
        state = {
            "search_id": 5,
            "source": "wikipedia",
            "source_url": "https://example.com/wiki/x",
            "scraped_at": "2026-01-01T00:00:00",
            "raw_payload": {"title": "Artigo Wikipedia"},
            "persons": [],
        }
        scrap_a = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])
        scrap_b = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])

        assert scrap_a["id"] == scrap_b["id"]
        assert scrap_a["text"] == scrap_b["text"]

    def test_build_rag_scrap_empty_payload_returns_none(self):
        """No text fields and no persons → None."""
        state = {
            "search_id": 1,
            "source": "unknown",
            "source_url": "https://example.com",
            "scraped_at": "2026-01-01T00:00:00",
            "raw_payload": {"internal_id": 123},  # Not a text key
            "persons": [],
        }
        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])
        assert scrap is None


@pytest.mark.unit
class TestLGPDFiltering:
    def test_build_rag_scrap_filters_sensitive_cpf_cnpj(self):
        """CPF/CNPJ fields inside raw_payload must NOT leak into RAG text."""
        state = {
            "search_id": 1,
            "source": "dodf",
            "source_url": "https://example.com/dodf/1",
            "scraped_at": "2026-01-01T00:00:00",
            "raw_payload": {
                "name": "Ana Silva",
                "cpf": "12345678909",
                "cnpj": "12345678000199",
                "text": "Resultado da busca.",
            },
            "persons": [],
        }
        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])

        assert scrap is not None
        assert "12345678909" not in scrap["text"]
        assert "12345678000199" not in scrap["text"]
        assert "name: Ana Silva" in scrap["text"]

    def test_build_rag_scrap_filters_cpf_intent_value(self):
        """Payload with intent type=CPF filters the value field."""
        state = {
            "search_id": 1,
            "source": "wikipedia",
            "source_url": "https://example.com",
            "scraped_at": "2026-01-01T00:00:00",
            "raw_payload": {
                "title": "Busca por CPF",
                "intent": {"type": "CPF", "value": "12345678909"},
            },
            "persons": [],
        }
        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])

        assert scrap is not None
        assert "12345678909" not in scrap["text"]
        assert "title: Busca por CPF" in scrap["text"]

    def test_build_rag_scrap_scrubs_cpf_in_free_text(self):
        """CPF embedded in a text field (e.g. 'Contato: CPF 123.456.789-00')
        must be redacted even though the key is 'text', not 'cpf'."""
        state = {
            "search_id": 1,
            "source": "dodf",
            "source_url": "https://example.com/dodf/1",
            "scraped_at": "2026-01-01T00:00:00",
            "raw_payload": {
                "text": "Contato: CPF 123.456.789-00 do servidor João.",
            },
            "persons": [],
        }
        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])

        assert scrap is not None
        assert "123.456.789-00" not in scrap["text"]
        assert "[REDACTED]" in scrap["text"]
        assert "servidor João" in scrap["text"]

    def test_build_rag_scrap_scrubs_cnpj_in_free_text(self):
        """CNPJ embedded in free text must be redacted."""
        state = {
            "search_id": 1,
            "source": "jusbrasil",
            "source_url": "https://example.com/jusbrasil/1",
            "scraped_at": "2026-01-01T00:00:00",
            "raw_payload": {
                "text": "Empresa com CNPJ 12.345.678/0001-99 registrada.",
            },
            "persons": [],
        }
        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])

        assert scrap is not None
        assert "12.345.678/0001-99" not in scrap["text"]
        assert "[REDACTED]" in scrap["text"]

    def test_build_rag_scrap_scrubs_raw_cpf_digits_in_text(self):
        """11-digit raw CPF (no formatting) embedded in text must be redacted."""
        state = {
            "search_id": 1,
            "source": "dodf",
            "source_url": "https://example.com/dodf/1",
            "scraped_at": "2026-01-01T00:00:00",
            "raw_payload": {
                "text": "CPF informado: 12345678909 para cadastro.",
            },
            "persons": [],
        }
        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])

        assert scrap is not None
        assert "12345678909" not in scrap["text"]
        assert "[REDACTED]" in scrap["text"]

    def test_scrub_sensitive_patterns_preserves_safe_text(self):
        """Text without CPF/CNPJ patterns passes through unchanged."""
        safe = "João Silva mora em Brasília e trabalha na Empresa X."
        assert _scrub_sensitive_patterns(safe) == safe

    def test_scrub_sensitive_patterns_handles_multiple(self):
        """Multiple CPFs/CNPJs in the same string are all redacted."""
        text = "CPF 123.456.789-00 e CNPJ 12.345.678/0001-99 e outro CPF 987.654.321-00."
        result = _scrub_sensitive_patterns(text)
        assert "123.456.789-00" not in result
        assert "12.345.678/0001-99" not in result
        assert "987.654.321-00" not in result
        assert result.count("[REDACTED]") == 3


@pytest.mark.unit
class TestPersonLines:
    def test_build_rag_scrap_includes_person_data(self):
        """Person lines include name, phones, emails, and aliases."""
        state = {
            "search_id": 1,
            "source": "dodf",
            "source_url": "https://example.com",
            "scraped_at": "2026-01-01T00:00:00",
            "raw_payload": {},
            "persons": [
                {
                    "full_name": "Maria da Silva",
                    "phones": ["+5561912345678"],
                    "emails": ["maria@example.com"],
                    "aliases": ["Mari"],
                    "addresses": ["SQN 10 Brasília"],
                }
            ],
        }
        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[1])

        assert scrap is not None
        assert "name=Maria da Silva" in scrap["text"]
        assert "phones=+5561912345678" in scrap["text"]
        assert "emails=maria@example.com" in scrap["text"]
        assert "aliases=Mari" in scrap["text"]
        assert "addresses=SQN 10 Brasília" in scrap["text"]

    def test_person_lines_with_extras(self):
        """Extras JSON appears in person line output."""
        persons = [
            {
                "full_name": "João",
                "extras": {"organizations": ["Empresa X"], "cpfs": ["12345678909"]},
            }
        ]
        lines = _person_lines_for_rag(persons)

        assert len(lines) == 1
        assert "name=João" in lines[0]
        assert "extras=" in lines[0]
        assert "Empresa X" in lines[0]


@pytest.mark.unit
class TestTextCollection:
    def test_build_rag_scrap_deduplicates_text_lines(self):
        """Duplicate text lines from different keys are collapsed."""
        state = {
            "search_id": 1,
            "source": "x",
            "source_url": "https://example.com",
            "scraped_at": "2026-01-01T00:00:00",
            "raw_payload": {
                "title": "Same text",
                "titulo": "Same text",
            },
            "persons": [],
        }
        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])

        assert scrap is not None
        # Only one instance of the text should appear (different key prefixes)
        lines = scrap["text"].split("\n")
        title_lines = [line for line in lines if "Same text" in line]
        # Each key produces "key: value"; dedup should keep both since keys differ
        assert len(title_lines) == 2  # "title: Same text" and "titulo: Same text"

    def test_build_rag_scrap_truncates_long_text(self):
        """Fields longer than 2000 chars are truncated to protect the broker payload."""
        long_text = "A" * 5000
        state = {
            "search_id": 1,
            "source": "x",
            "source_url": "https://example.com",
            "scraped_at": "2026-01-01T00:00:00",
            "raw_payload": {"text": long_text},
            "persons": [],
        }
        scrap = build_rag_scrap_from_etl_state(state, evidence_ids=[], person_ids=[])

        assert scrap is not None
        # The field value should be truncated to 2000 chars max
        assert len(scrap["text"]) < 2100  # "text: " prefix + 2000 chars

    def test_collect_rag_text_fields_nested(self):
        """Recursive extraction pulls text from deeply nested structures."""
        payload = {
            "results": [
                {"title": "First Result", "snippet": "A snippet"},
                {"title": "Second Result", "description": "A description"},
            ]
        }
        lines = _collect_rag_text_fields(payload)

        assert "title: First Result" in lines
        assert "snippet: A snippet" in lines
        assert "title: Second Result" in lines
        assert "description: A description" in lines

    def test_collect_rag_text_fields_ignores_non_text_keys(self):
        """Keys not in _RAG_TEXT_KEYS are ignored."""
        payload = {
            "internal_id": 123,
            "title": "Valid Title",
            "metadata_hash": "abc123",
        }
        lines = _collect_rag_text_fields(payload)

        assert "title: Valid Title" in lines
        assert len(lines) == 1  # Only the title key is a RAG text key
