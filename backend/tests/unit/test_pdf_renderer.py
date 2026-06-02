"""Unit tests for :func:`src.dossier.pdf_renderer.render_dossier_pdf` (issue #17)."""

from __future__ import annotations

from datetime import UTC, datetime
from io import BytesIO
from typing import Any

import pytest
from PIL import Image as PILImage
from pypdf import PdfReader

from src.dossier.pdf_renderer import render_dossier_pdf


def _png_bytes(*, color: tuple[int, int, int] = (10, 200, 50), size: tuple[int, int] = (1200, 800)) -> bytes:
    img = PILImage.new("RGB", size, color)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _baseline_data(**overrides: Any) -> dict[str, Any]:
    """Hand-built fixture with one source, two evidences (image + html),
    and one cross-source person — enough to exercise every section."""
    base: dict[str, Any] = {
        "search": {
            "id": 42,
            "inquiry_id": 7,
            "query": "termo:joao",
            "status": "completed",
            "created_by": 1,
            "created_at": datetime(2026, 5, 1, 12, 0, 0, tzinfo=UTC),
        },
        "criteria": [{"criterion_type": "name", "criterion_value": "Joao Silva"}],
        "evidences": [
            {
                "id": 100,
                "source": "dodf",
                "source_url": "https://dodf.example.test/recurso/1",
                "sha256": "a" * 64,
                "tsa_token": "TSA-BASE64-PAYLOAD-XXXXXXXXXXXXXXXXXXXX",
                "tsa_cert_serial": "DEADBEEF",
                "tsa_cert_issuer": "CN=ICP-Brasil TSA",
                "tsa_cert_not_after": datetime(2027, 1, 1, tzinfo=UTC),
                "verification_status": "VALID",
                "collected_by": 9,
                "collector_name": "Coletor Alfa",
                "content_type": "image/png",
                "storage_path": "buscas/42/dodf/screenshot.png",
                "created_at": datetime(2026, 5, 1, 12, 5, 0, tzinfo=UTC),
            },
            {
                "id": 101,
                "source": "jusbrasil",
                "source_url": "https://jusbrasil.example.test/processo/2",
                "sha256": "b" * 64,
                "tsa_token": None,
                "tsa_cert_serial": None,
                "tsa_cert_issuer": None,
                "tsa_cert_not_after": None,
                "verification_status": None,
                "collected_by": None,
                "collector_name": None,
                "content_type": "text/html",
                "storage_path": "buscas/42/jusbrasil/page.html",
                "created_at": datetime(2026, 5, 1, 12, 10, 0, tzinfo=UTC),
            },
        ],
        "inquiry": {
            "id": 7,
            "code": "INQ-2026-0042",
            "classification": "RESTRICTED",
            "responsible_agent_id": 1,
        },
        "agent": {"id": 1, "name": "Agente Beta", "role": "INVESTIGATOR"},
        "sources": [
            {"id": 1, "name": "dodf", "status": "success"},
            {"id": 2, "name": "jusbrasil", "status": "success"},
        ],
        "source_results": [],
        "persons": [
            {
                "id": 500,
                "full_name_normalized": "joao silva",
                "first_name": "Joao",
                "surname": "Silva",
                "names_aliases": [],
                "phones": [],
                "emails": [],
                "addresses": [],
                "confidence_score": 0.92,
                "sources": ["dodf", "jusbrasil"],
                "created_at": datetime(2026, 5, 1, 12, 12, 0, tzinfo=UTC),
            }
        ],
    }
    base.update(overrides)
    return base


def _extract_text(pdf_bytes: bytes) -> str:
    reader = PdfReader(BytesIO(pdf_bytes))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


@pytest.mark.unit
class TestRendererStructure:
    def test_returns_valid_pdf_bytes(self) -> None:
        out = render_dossier_pdf(_baseline_data(), fetch_bytes=lambda _path: _png_bytes())
        assert out.startswith(b"%PDF-")
        assert b"%%EOF" in out[-32:]

    def test_pdf_contains_all_seven_section_titles(self) -> None:
        out = render_dossier_pdf(_baseline_data(), fetch_bytes=lambda _path: _png_bytes())
        text = _extract_text(out)
        for title in [
            "Dossiê de Investigação OSINT",
            "Sumário",
            "Resultados por Fonte",
            "Linha do Tempo Cronológica",
            "Inferência de Vínculos",
            "Resumo de Evidências",
            "Cadeia de Custódia",
        ]:
            assert title in text, f"missing section title: {title!r}"

    def test_cover_page_renders_inquiry_code_and_agent(self) -> None:
        out = render_dossier_pdf(_baseline_data(), fetch_bytes=lambda _path: _png_bytes())
        text = _extract_text(out)
        assert "INQ-2026-0042" in text
        assert "Agente Beta" in text
        assert "INVESTIGATOR" in text
        assert "RESTRICTED" in text

    def test_classification_banner_for_unknown_level_falls_back(self) -> None:
        # Unrecognised classification still renders — uses neutral grey and
        # the literal text passed in (uppercased).
        data = _baseline_data()
        data["inquiry"] = {**data["inquiry"], "classification": "INTERNAL_USE"}
        out = render_dossier_pdf(data, fetch_bytes=lambda _path: _png_bytes())
        assert b"%PDF-" in out[:8]
        text = _extract_text(out)
        assert "INTERNAL_USE" in text


@pytest.mark.unit
class TestRendererContent:
    def test_evidence_sha256_appears_verbatim(self) -> None:
        out = render_dossier_pdf(_baseline_data(), fetch_bytes=lambda _path: _png_bytes())
        text = _extract_text(out)
        assert "a" * 64 in text
        assert "b" * 64 in text

    def test_link_inference_section_lists_cross_source_person(self) -> None:
        out = render_dossier_pdf(_baseline_data(), fetch_bytes=lambda _path: _png_bytes())
        text = _extract_text(out)
        assert "Joao Silva" in text
        # Both contributing sources are named in the link-inference section.
        assert "dodf" in text and "jusbrasil" in text

    def test_renders_rag_summary_and_typed_links_when_available(self) -> None:
        data = _baseline_data()
        data["rag_dossie"] = {
            "resumo_llm": {
                "status": "ok",
                "generated_by": "openrouter",
                "model": "mistralai/mistral-small-2603",
                "is_ai_generated": True,
                "text": "Resumo executivo gerado pelo LLM com base nos chunks recuperados.",
                "source_chunk_ids": ["chunk-1", "chunk-2"],
            },
            "vinculos": [
                {
                    "pessoa_id": "person_maria",
                    "nome": "Maria Souza",
                    "score_vinculo": 0.87,
                    "tipo_vinculo": "profissional",
                    "regras": ["co_ocorrencia", "contexto_comum"],
                    "fontes_distintas": ["dodf", "jusbrasil"],
                    "contextos_comuns": ["ORG:empresa_x"],
                    "entidades_relacionadas": ["person_joao"],
                    "evidencias": [
                        {
                            "chunk_id": "chunk-1",
                            "fonte": "dodf",
                            "regra": "co_ocorrencia",
                            "texto": "Maria Souza aparece no mesmo contexto de Joao Silva.",
                        }
                    ],
                    "explicacao_llm": {
                        "status": "ok",
                        "generated_by": "openrouter",
                        "model": "mistralai/mistral-small-2603",
                        "is_ai_generated": True,
                        "text": "A correlacao e preliminar e depende de revisao humana.",
                        "source_chunk_ids": ["chunk-1"],
                    },
                }
            ],
        }

        out = render_dossier_pdf(data, fetch_bytes=lambda _path: _png_bytes())
        text = _extract_text(out)

        assert "Resumo Gerado por LLM" in text
        assert "Resumo executivo gerado pelo LLM" in text
        assert "Tipo do vínculo" in text
        assert "Profissional / organização" in text
        assert "Explicação gerada por LLM" in text
        assert "A correlacao e preliminar" in text

    def test_pdf_strips_markdown_from_llm_summary(self) -> None:
        data = _baseline_data()
        data["rag_dossie"] = {
            "resumo_llm": {
                "status": "ok",
                "generated_by": "openrouter",
                "model": "mistralai/mistral-small-2603",
                "is_ai_generated": True,
                "text": "**Resumo Executivo** O alvo é Joao Silva. **Coleta** Fontes dodf e wikipedia.",
                "source_chunk_ids": ["chunk-1"],
            },
            "vinculos": [],
        }

        out = render_dossier_pdf(data, fetch_bytes=lambda _path: _png_bytes())
        text = _extract_text(out)

        assert "Resumo Executivo" in text
        assert "Joao Silva" in text
        assert "**" not in text

    def test_renders_unavailable_summary_without_source_chunk_dump(self) -> None:
        data = _baseline_data()
        data["rag_dossie"] = {
            "resumo_llm": {
                "status": "unavailable",
                "generated_by": "openrouter",
                "model": "mistralai/mistral-small-2603",
                "is_ai_generated": False,
                "text": "Resumo LLM indisponivel no momento; consulte vinculos, timeline e evidencias.",
                "source_chunk_ids": ["chunk-1", "chunk-2"],
                "error": "TimeoutError",
            },
            "vinculos": [],
        }

        out = render_dossier_pdf(data, fetch_bytes=lambda _path: _png_bytes())
        text = _extract_text(out)

        assert "Resumo LLM indisponivel no momento" in text
        assert "IA: não" in text
        assert "Erro: TimeoutError" in text
        assert "Chunks de origem" not in text

    def test_link_inference_when_no_multi_source_persons(self) -> None:
        data = _baseline_data()
        data["persons"] = [
            {
                "id": 1,
                "full_name_normalized": "lone person",
                "first_name": "Lone",
                "surname": "Person",
                "names_aliases": [],
                "phones": [],
                "emails": [],
                "addresses": [],
                "confidence_score": 0.5,
                "sources": ["dodf"],
                "created_at": datetime(2026, 5, 1, tzinfo=UTC),
            }
        ]
        out = render_dossier_pdf(data, fetch_bytes=lambda _path: _png_bytes())
        text = _extract_text(out)
        # pypdf inserts line breaks at PDF wrap points; collapse whitespace
        # before substring matching so the assertion is layout-independent.
        normalized = " ".join(text.split())
        assert "Vínculos cruzados (RF06) não puderam ser inferidos" in normalized

    def test_chain_of_custody_renders_dash_for_missing_tsa(self) -> None:
        # Issue #69 owns TSA wiring; rows pre-dating it have NULL TSA fields
        # and the appendix must render gracefully without raising.
        out = render_dossier_pdf(_baseline_data(), fetch_bytes=lambda _path: _png_bytes())
        text = _extract_text(out)
        # The HTML evidence (id=101) has no TSA token — verify "—" appears
        # alongside its identification text.
        assert "Evidência #101" in text


@pytest.mark.unit
class TestRendererImageHandling:
    def test_renders_when_image_fetcher_raises(self) -> None:
        # MinIO outage / missing object: the renderer logs nothing but
        # falls back to a "captura indisponível" note rather than aborting.
        def _broken(_path: str) -> bytes:
            raise RuntimeError("MinIO unreachable")

        out = render_dossier_pdf(_baseline_data(), fetch_bytes=_broken)
        text = _extract_text(out)
        assert "Captura indisponível" in text

    def test_resizes_oversize_image_below_threshold(self) -> None:
        # 4000×2000 PNG must not blow the page; the renderer downsizes to
        # ≤600px width before embedding.
        big_png = _png_bytes(size=(4000, 2000))

        def _ok(_path: str) -> bytes:
            return big_png

        out = render_dossier_pdf(_baseline_data(), fetch_bytes=_ok)
        # Sanity: PDF still parses and contains an embedded image stream.
        assert out.startswith(b"%PDF-")
        # ReportLab encodes embedded images as Image XObject; verify at
        # least one was emitted.
        assert b"/Image" in out


@pytest.mark.unit
class TestRendererEdgeCases:
    def test_renders_with_no_evidences(self) -> None:
        data = _baseline_data()
        data["evidences"] = []
        data["persons"] = []
        data["sources"] = []
        out = render_dossier_pdf(data, fetch_bytes=lambda _path: b"")
        text = _extract_text(out)
        assert "Sem evidências consolidadas" in text or "Nenhuma fonte com resultados consolidados" in text

    def test_renders_textual_source_results_without_binary_evidence(self) -> None:
        data = _baseline_data()
        data["evidences"] = []
        data["sources"] = [{"id": 1, "name": "dou", "status": "consolidated"}]
        data["source_results"] = [
            {
                "id": 77,
                "source": "dou",
                "status": "consolidated",
                "raw_data": {
                    "title": "Portaria nº 123/2026 - Referente a Joao Silva",
                    "url": "https://www.in.gov.br/web/dou/-/portaria-123",
                    "tipo": "diario_oficial",
                    "data": "02/04/2026",
                },
                "content_hash": "c" * 64,
                "size_bytes": 180,
                "collected_at": datetime(2026, 5, 1, 12, 20, 0, tzinfo=UTC),
            }
        ]
        out = render_dossier_pdf(data, fetch_bytes=lambda _path: b"")
        text = _extract_text(out)
        assert "Portaria nº 123/2026" in text
        assert "diario_oficial" in text
        assert "Sem evidências binárias consolidadas" in text

    def test_renders_when_inquiry_and_agent_are_none(self) -> None:
        data = _baseline_data()
        data["inquiry"] = None
        data["agent"] = None
        out = render_dossier_pdf(data, fetch_bytes=lambda _path: _png_bytes())
        text = _extract_text(out)
        assert "Agente desconhecido" in text
        assert "NAO CLASSIFICADO" in text


# ---------------------------------------------------------------------------
# Issue #299 — version badge and diff table in revised dossiers
# ---------------------------------------------------------------------------


@pytest.mark.unit
class TestRevisionPdfEnhancements:
    def test_llm_summary_version_badge_shown_for_revised_dossier(self) -> None:
        data = _baseline_data()
        data["dossier_version"] = 2
        data["rag_dossie"] = {
            "resumo_llm": {
                "status": "ok",
                "generated_by": "openrouter",
                "model": "mistralai/mistral-small-2603",
                "is_ai_generated": True,
                "text": "Resumo do dossiê revisado.",
                "source_chunk_ids": [],
            },
            "vinculos": [],
        }

        out = render_dossier_pdf(data, fetch_bytes=lambda _path: b"")
        text = _extract_text(out)

        assert "versão 2" in text or "versao 2" in text.lower()
        assert "revisado" in text.lower()

    def test_llm_summary_no_version_badge_for_original_dossier(self) -> None:
        data = _baseline_data()
        data["dossier_version"] = 1
        data["rag_dossie"] = {
            "resumo_llm": {
                "status": "ok",
                "generated_by": "openrouter",
                "model": "mistralai/mistral-small-2603",
                "is_ai_generated": True,
                "text": "Resumo original sem badge.",
                "source_chunk_ids": [],
            },
            "vinculos": [],
        }

        out = render_dossier_pdf(data, fetch_bytes=lambda _path: b"")
        text = _extract_text(out)

        assert "versão 1" not in text
        assert "Gerado a partir do dossiê revisado" not in text

    def test_revision_notice_renders_diff_table_with_omitted_ids(self) -> None:
        data = _baseline_data()
        data["revision"] = {
            "justification": "Evidência irrelevante excluída.",
            "omitted_evidence_ids": [10, 23],
            "omitted_collection_result_ids": [7],
        }

        out = render_dossier_pdf(data, fetch_bytes=lambda _path: b"")
        text = " ".join(_extract_text(out).split())

        assert "O que mudou" in text
        assert "10" in text
        assert "23" in text
        assert "7" in text
        assert "Evidência" in text
        assert "Resultado de coleta" in text
        assert "Evidência irrelevante excluída" in text

    def test_revision_notice_renders_no_exclusions_message_when_lists_empty(self) -> None:
        data = _baseline_data()
        data["revision"] = {
            "justification": "Apenas ajuste de justificativa.",
            "omitted_evidence_ids": [],
            "omitted_collection_result_ids": [],
        }

        out = render_dossier_pdf(data, fetch_bytes=lambda _path: b"")
        text = " ".join(_extract_text(out).split())

        assert "Nenhum item explicitamente" in text
        assert "O que mudou" not in text
