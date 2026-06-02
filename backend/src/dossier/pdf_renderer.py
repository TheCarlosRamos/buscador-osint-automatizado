"""Real PDF dossier renderer — issue #17.

Consumes the dict produced by
:func:`src.dossier.service.preparar_dados_para_relatorio` and writes a
7-section, evidence-grade PDF in Portuguese:

    1. Capa (cover)
    2. Sumário (table of contents)
    3. Resultados por Fonte (per-source sections, embedded screenshots)
    4. Linha do Tempo Cronológica (timeline)
    5. Inferência de Vínculos (cross-source persons — RF06)
    6. Resumo de Evidências (evidence summary with SHA-256)
    7. Cadeia de Custódia (chain-of-custody appendix)

Renderer keeps zero ORM coupling — the data dict is the only input and
``fetch_bytes`` is injected so unit tests can stub MinIO. The default
implementation imports :func:`storage.services.verify_and_get_evidencia`
lazily so importing this module does not require boto3/credentials.

Per-evidence SHA-256 hashes printed beneath each embedded screenshot.
TSA fields render as ``"—"`` when ``None`` so a row that pre-dates #69
TSA wiring still renders cleanly.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    HRFlowable,
    Image,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

_PAGE_MARGIN = 2 * cm
_MAX_IMAGE_WIDTH_PX = 600
_MAX_IMAGE_PRINT_WIDTH = 14 * cm

_CLASSIFICATION_COLORS: dict[str, colors.Color] = {
    "PUBLIC": colors.HexColor("#4CAF50"),
    "PUBLICO": colors.HexColor("#4CAF50"),
    "RESTRICTED": colors.HexColor("#FFC107"),
    "RESTRITO": colors.HexColor("#FFC107"),
    "CONFIDENTIAL": colors.HexColor("#FF9800"),
    "CONFIDENCIAL": colors.HexColor("#FF9800"),
    "SECRET": colors.HexColor("#D32F2F"),
    "SECRETO": colors.HexColor("#D32F2F"),
}

FetchBytes = Callable[[str], bytes]


def _default_fetch_bytes(storage_path: str) -> bytes:
    from storage.services import verify_and_get_evidencia  # noqa: PLC0415

    return verify_and_get_evidencia(storage_path)


def render_dossier_pdf(
    data: dict[str, Any],
    *,
    fetch_bytes: FetchBytes | None = None,
) -> bytes:
    """Render the 7-section dossier PDF as bytes.

    ``data`` must follow the schema documented on
    :func:`src.dossier.service.preparar_dados_para_relatorio`.
    """
    fetcher: FetchBytes = fetch_bytes or _default_fetch_bytes

    buffer = BytesIO()
    inquiry = data.get("inquiry") or {}
    classification = (inquiry.get("classification") or "").upper() or "NAO CLASSIFICADO"
    approved = bool(data.get("approval_metadata"))

    styles = _build_styles()

    doc = _DossierDoc(
        buffer,
        pagesize=A4,
        leftMargin=_PAGE_MARGIN,
        rightMargin=_PAGE_MARGIN,
        topMargin=_PAGE_MARGIN + 1 * cm,
        bottomMargin=_PAGE_MARGIN,
        inquiry_code=inquiry.get("code") or "—",
        classification=classification,
        approved=approved,
    )

    story: list[Any] = []
    story.extend(_section_cover(data, styles))
    story.extend(_revision_notice(data, styles))
    story.append(PageBreak())
    story.extend(_section_toc(styles))
    story.append(PageBreak())
    story.extend(_section_per_source(data, styles, fetcher))
    story.append(PageBreak())
    story.extend(_section_timeline(data, styles))
    story.append(PageBreak())
    story.extend(_section_llm_summary(data, styles))
    story.append(PageBreak())
    story.extend(_section_link_inference(data, styles))
    story.append(PageBreak())
    story.extend(_section_evidence_summary(data, styles))
    story.append(PageBreak())
    story.extend(_section_chain_of_custody(data, styles))

    doc.multiBuild(story)
    return buffer.getvalue()


class _DossierDoc(BaseDocTemplate):
    """Document template that paints header/footer on every page and
    routes ``TOCH1``-styled paragraphs into the TableOfContents flowable."""

    def __init__(
        self, *args: Any, inquiry_code: str, classification: str, approved: bool = False, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self._inquiry_code = inquiry_code
        self._classification = "APROVADO" if approved else classification
        self._approved = approved
        frame = Frame(
            self.leftMargin,
            self.bottomMargin,
            self.width,
            self.height,
            id="content",
        )
        self.addPageTemplates([PageTemplate(id="default", frames=[frame], onPage=self._draw_chrome)])

    def _draw_chrome(self, canvas: Any, _doc: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.grey)
        header_left = f"Inquérito {self._inquiry_code}"
        header_right = self._classification
        canvas.drawString(self.leftMargin, A4[1] - 1.2 * cm, header_left)
        canvas.drawRightString(A4[0] - self.rightMargin, A4[1] - 1.2 * cm, header_right)
        canvas.setStrokeColor(colors.lightgrey)
        canvas.line(
            self.leftMargin,
            A4[1] - 1.4 * cm,
            A4[0] - self.rightMargin,
            A4[1] - 1.4 * cm,
        )
        canvas.drawString(self.leftMargin, 1 * cm, _format_dt(datetime.utcnow()))
        canvas.drawRightString(A4[0] - self.rightMargin, 1 * cm, f"Página {canvas.getPageNumber()}")
        canvas.restoreState()

    def afterFlowable(self, flowable: Any) -> None:  # noqa: N802 — ReportLab hook name
        if isinstance(flowable, Paragraph) and flowable.style.name == "TOCH1":
            self.notify("TOCEntry", (0, flowable.getPlainText(), self.page))


def _build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    styles: dict[str, ParagraphStyle] = {
        "title": ParagraphStyle("Title", parent=base["Title"], fontSize=22, leading=26, spaceAfter=18),
        "h1": ParagraphStyle("TOCH1", parent=base["Heading1"], fontSize=16, leading=20, spaceBefore=12, spaceAfter=10),
        "h2": ParagraphStyle("H2", parent=base["Heading2"], fontSize=13, leading=16, spaceBefore=8, spaceAfter=6),
        "body": ParagraphStyle("Body", parent=base["BodyText"], fontSize=10, leading=13),
        "mono": ParagraphStyle(
            "Mono", parent=base["BodyText"], fontName="Courier", fontSize=8, leading=10, wordWrap="CJK"
        ),
        "small": ParagraphStyle("Small", parent=base["BodyText"], fontSize=8, leading=10, textColor=colors.grey),
        "banner": ParagraphStyle(
            "Banner",
            parent=base["Title"],
            fontSize=18,
            leading=22,
            alignment=1,
            textColor=colors.white,
        ),
    }
    return styles


def _section_cover(data: dict[str, Any], styles: dict[str, ParagraphStyle]) -> list[Any]:
    """Cover page — inquiry code, generation date, agent, classification or approval banner."""
    inquiry = data.get("inquiry") or {}
    agent = data.get("agent") or {}
    search = data.get("search") or {}
    approval = data.get("approval_metadata")

    code = inquiry.get("code") or "—"
    classification = (inquiry.get("classification") or "NAO CLASSIFICADO").upper()
    agent_name = agent.get("name") or "Agente desconhecido"
    agent_role = agent.get("role") or "—"
    created_at = search.get("created_at")

    kv_rows = [
        ("Inquérito", code),
        ("Data de geração", _format_dt(datetime.utcnow())),
        ("Data da busca", _format_dt(created_at)),
        ("Agente gerador", f"{agent_name} ({agent_role})"),
    ]
    if approval:
        approved_at = approval.get("approved_at") or ""
        kv_rows.append(("Aprovado em", _format_dt(approved_at) if approved_at else "—"))

    if approval:
        banner = _classification_banner("APROVADO", colors.HexColor("#1a7a3c"), styles)
    else:
        banner_color = _CLASSIFICATION_COLORS.get(classification, colors.HexColor("#607D8B"))
        banner = _classification_banner(classification, banner_color, styles)

    flow: list[Any] = [
        Spacer(1, 3 * cm),
        Paragraph("Dossiê de Investigação OSINT", styles["title"]),
        Spacer(1, 0.4 * cm),
        Paragraph(
            "Polícia Civil do Distrito Federal — Buscador OSINT Automatizado",
            styles["body"],
        ),
        Spacer(1, 1.2 * cm),
        _kv_table(kv_rows),
        Spacer(1, 1.5 * cm),
        banner,
    ]
    return flow


def _revision_notice(data: dict[str, Any], styles: dict[str, ParagraphStyle]) -> list[Any]:
    revision = data.get("revision")
    if not revision:
        return []
    omitted_evidence_ids = revision.get("omitted_evidence_ids") or []
    omitted_collection_result_ids = revision.get("omitted_collection_result_ids") or []
    flow: list[Any] = [
        Spacer(1, 1 * cm),
        Paragraph("Aviso de revisão do dossiê", styles["h2"]),
        Paragraph(
            "Esta versão omite itens selecionados pelo investigador. Os dados brutos e versões anteriores permanecem "
            "preservados para auditoria e cadeia de custódia.",
            styles["body"],
        ),
        Spacer(1, 0.2 * cm),
        _kv_table([("Justificativa", revision.get("justification") or "—")]),
    ]
    omitted_rows: list[tuple[str, str]] = [
        *[(str(eid), "Evidência") for eid in omitted_evidence_ids],
        *[(str(rid), "Resultado de coleta") for rid in omitted_collection_result_ids],
    ]
    if omitted_rows:
        flow.append(Spacer(1, 0.3 * cm))
        flow.append(Paragraph("O que mudou — itens excluídos desta versão", styles["h2"]))
        table_data = [["ID", "Tipo"]] + [[row[0], row[1]] for row in omitted_rows]
        diff_table = Table(table_data, colWidths=[3 * cm, 9 * cm])
        diff_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#455A64")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f5f5")]),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cccccc")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        flow.append(diff_table)
    else:
        flow.append(Spacer(1, 0.1 * cm))
        flow.append(Paragraph("Nenhum item explicitamente excluído nesta revisão.", styles["body"]))
    return flow


def _section_toc(styles: dict[str, ParagraphStyle]) -> list[Any]:
    """Table of contents — auto-populated from ``TOCH1`` paragraphs."""
    toc = TableOfContents()
    toc.levelStyles = [
        ParagraphStyle("TOCEntry", fontName="Helvetica", fontSize=11, leftIndent=0, firstLineIndent=0, leading=18)
    ]
    return [Paragraph("Sumário", styles["h2"]), Spacer(1, 0.3 * cm), toc]


def _section_per_source(
    data: dict[str, Any],
    styles: dict[str, ParagraphStyle],
    fetcher: FetchBytes,
) -> list[Any]:
    """One subsection per source, with embedded screenshots when available."""
    flow: list[Any] = [Paragraph("Resultados por Fonte", styles["h1"])]
    sources = data.get("sources") or []
    evidences = data.get("evidences") or []
    source_results = data.get("source_results") or []

    if not sources and not evidences and not source_results:
        flow.append(Paragraph("Nenhuma fonte com resultados consolidados.", styles["body"]))
        return flow

    grouped = _group_results_by_source(evidences, source_results, sources)

    if not grouped:
        flow.append(Paragraph("Nenhum resultado consolidado.", styles["body"]))
        return flow

    for source_name, source_status, source_evidences, textual_results in grouped:
        flow.append(Spacer(1, 0.2 * cm))
        flow.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#cccccc")))
        flow.append(Spacer(1, 0.1 * cm))
        flow.append(Paragraph(f"Fonte: {source_name}", styles["h2"]))
        flow.append(Paragraph(f"Status da coleta: {source_status or '—'}", styles["small"]))
        if not textual_results and not source_evidences:
            flow.append(Paragraph("Sem resultados consolidados para esta fonte.", styles["body"]))
            continue
        for result in textual_results:
            flow.extend(_render_source_result_block(result, styles))
        for ev in source_evidences:
            flow.extend(_render_evidence_block(ev, styles, fetcher))
    return flow


def _section_timeline(data: dict[str, Any], styles: dict[str, ParagraphStyle]) -> list[Any]:
    """Chronological table — every evidence row sorted by ``created_at``."""
    flow: list[Any] = [Paragraph("Linha do Tempo Cronológica", styles["h1"])]
    events = [
        {
            "at": ev.get("created_at"),
            "source": ev.get("source"),
            "hash": _short_sha(ev.get("sha256")),
            "url": ev.get("source_url"),
        }
        for ev in data.get("evidences") or []
    ]
    events.extend(
        {
            "at": result.get("collected_at"),
            "source": result.get("source"),
            "hash": _short_sha(result.get("content_hash")),
            "url": _source_result_url(result),
        }
        for result in data.get("source_results") or []
    )
    events = sorted(events, key=lambda e: _sort_dt(e.get("at")))
    if not events:
        flow.append(Paragraph("Sem eventos registrados.", styles["body"]))
        return flow

    rows = [["Data/Hora (UTC)", "Fonte", "Hash (16)", "URL"]]
    for event in events:
        rows.append(
            [
                _format_dt(event.get("at")),
                event.get("source") or "—",
                event.get("hash") or "—",
                _truncate(event.get("url"), 60),
            ]
        )
    flow.append(_data_table(rows, col_widths=[3.4 * cm, 3 * cm, 3 * cm, 7.6 * cm]))
    return flow


def _section_llm_summary(data: dict[str, Any], styles: dict[str, ParagraphStyle]) -> list[Any]:
    """RAG/LLM executive summary for the generated dossier."""
    flow: list[Any] = [Paragraph("Resumo Gerado por LLM", styles["h1"])]
    dossier_version = data.get("dossier_version")
    if dossier_version and dossier_version > 1:
        flow.append(
            Paragraph(
                _safe(f"Gerado a partir do dossiê revisado — versão {dossier_version}"),
                styles["small"],
            )
        )
        flow.append(Spacer(1, 0.15 * cm))
    rag_dossie = data.get("rag_dossie") or {}
    resumo_llm = rag_dossie.get("resumo_llm") or {}
    summary_text = resumo_llm.get("text")

    if summary_text:
        from src.dossier.llm_plain_text import plain_text_from_llm_output  # noqa: PLC0415

        blocks = _split_summary_paragraphs(plain_text_from_llm_output(str(summary_text)))
        for index, block in enumerate(blocks):
            flow.append(Paragraph(_safe(block), styles["body"]))
            if index < len(blocks) - 1:
                flow.append(Spacer(1, 0.15 * cm))
        flow.append(Spacer(1, 0.3 * cm))
        is_ai_generated = resumo_llm.get("is_ai_generated")
        ai_label = "IA: sim" if is_ai_generated is True else "IA: não"
        flow.append(
            Paragraph(
                _safe(
                    " | ".join(
                        [
                            f"Status: {resumo_llm.get('status') or '—'}",
                            f"Gerador: {resumo_llm.get('generated_by') or '—'}",
                            f"Modelo: {resumo_llm.get('model') or '—'}",
                            ai_label,
                            f"Erro: {resumo_llm.get('error')}" if resumo_llm.get("error") else "",
                        ]
                    )
                    .replace(" |  | ", " | ")
                    .strip(" |")
                ),
                styles["small"],
            )
        )
        source_chunk_ids = resumo_llm.get("source_chunk_ids") or []
        if source_chunk_ids and resumo_llm.get("status") == "ok":
            chunks_text = f"Chunks de origem: {', '.join(map(str, source_chunk_ids[:12]))}"
            flow.append(Paragraph(_safe(chunks_text), styles["small"]))
        return flow

    rag_status = rag_dossie.get("status")
    if rag_status in {"skipped", "unavailable"}:
        flow.append(
            Paragraph(
                _safe(
                    "O serviço RAG/LLM foi requisitado, mas não retornou resumo para este dossiê "
                    f"(status: {rag_status}; motivo: {rag_dossie.get('reason') or '—'})."
                ),
                styles["body"],
            )
        )
    else:
        flow.append(Paragraph("Resumo LLM não retornado pelo serviço RAG para este dossiê.", styles["body"]))
    return flow


def _section_link_inference(data: dict[str, Any], styles: dict[str, ParagraphStyle]) -> list[Any]:
    """RF06 — prefer RAG inferred links, fall back to legacy person-source correlation."""
    flow: list[Any] = [Paragraph("Inferência de Vínculos", styles["h1"])]
    rag_dossie = data.get("rag_dossie") or {}
    rag_links = rag_dossie.get("vinculos") or []
    if rag_links:
        flow.append(
            Paragraph(
                "Vínculos requisitados ao serviço RAG e inferidos por regras determinísticas de NER/RAG. "
                "As explicações LLM abaixo são apoio textual para revisão humana.",
                styles["body"],
            )
        )
        for link in rag_links:
            flow.extend(_render_rag_link(link, styles))
        return flow

    if rag_dossie.get("status") in {"skipped", "unavailable"}:
        flow.append(
            Paragraph(
                _safe(
                    "O serviço RAG foi requisitado, mas a inferência especializada não ficou disponível "
                    f"(status: {rag_dossie.get('status')}; motivo: {rag_dossie.get('reason') or '—'}). "
                    "Abaixo segue a correlação local por múltiplas fontes."
                ),
                styles["body"],
            )
        )
        flow.append(Spacer(1, 0.4 * cm))

    persons = data.get("persons") or []

    multi_source = [p for p in persons if len(p.get("sources") or []) >= 2]
    single_source = [p for p in persons if len(p.get("sources") or []) < 2]

    if not multi_source:
        flow.append(
            Paragraph(
                "Nenhuma entidade foi identificada por mais de uma fonte. "
                "Vínculos cruzados (RF06) não puderam ser inferidos.",
                styles["body"],
            )
        )
    else:
        flow.append(
            Paragraph(
                "As entidades a seguir foram identificadas por múltiplas fontes "
                "independentes, conforme requisito RF06:",
                styles["body"],
            )
        )
        for person in multi_source:
            flow.append(Spacer(1, 0.3 * cm))
            flow.append(Paragraph(_person_display_name(person), styles["h2"]))
            flow.append(
                Paragraph(
                    f"Confiança: {float(person.get('confidence_score') or 0.0):.3f}",
                    styles["small"],
                )
            )
            sources = ", ".join(person.get("sources") or [])
            flow.append(Paragraph(f"Fontes: {sources}", styles["body"]))

    if single_source:
        flow.append(Spacer(1, 0.6 * cm))
        flow.append(Paragraph("Demais entidades", styles["h2"]))
        flow.append(
            Paragraph(
                f"{len(single_source)} entidade(s) com fonte única registrada — "
                "ver Resumo de Evidências para detalhes.",
                styles["body"],
            )
        )
        for person in single_source:
            sources = ", ".join(person.get("sources") or []) or "—"
            flow.append(
                Paragraph(
                    f"{_person_display_name(person)} — confiança "
                    f"{float(person.get('confidence_score') or 0.0):.3f}; fontes: {sources}",
                    styles["small"],
                )
            )
    return flow


def _render_rag_link(link: dict[str, Any], styles: dict[str, ParagraphStyle]) -> list[Any]:
    flow: list[Any] = [Spacer(1, 0.3 * cm)]
    title = link.get("nome") or link.get("pessoa_id") or "Vínculo sem entidade nomeada"
    flow.append(Paragraph(_safe(title), styles["h2"]))
    rows = [
        ("Tipo do vínculo", _format_link_type(link.get("tipo_vinculo"))),
        ("Score", f"{float(link.get('score_vinculo') or 0.0):.3f}"),
        ("Fontes distintas", ", ".join(link.get("fontes_distintas") or []) or "—"),
        ("Regras acionadas", ", ".join(link.get("regras") or []) or "—"),
        ("Contextos comuns", ", ".join(link.get("contextos_comuns") or []) or "—"),
        ("Entidades relacionadas", ", ".join(link.get("entidades_relacionadas") or []) or "—"),
    ]
    flow.append(_kv_table(rows))

    explicacao = link.get("explicacao_llm") or {}
    if explicacao.get("text"):
        flow.append(Spacer(1, 0.2 * cm))
        flow.append(Paragraph("Explicação gerada por LLM", styles["h2"]))
        flow.append(Paragraph(_safe(explicacao.get("text")), styles["body"]))
        flow.append(
            Paragraph(
                _safe(
                    " | ".join(
                        [
                            f"Status: {explicacao.get('status') or '—'}",
                            f"Gerador: {explicacao.get('generated_by') or '—'}",
                            f"Modelo: {explicacao.get('model') or '—'}",
                        ]
                    )
                ),
                styles["small"],
            )
        )

    evidencias = link.get("evidencias") or []
    if evidencias:
        rows = [["Chunk", "Fonte", "Regra", "Trecho"]]
        for evidence in evidencias[:5]:
            rows.append(
                [
                    _truncate(evidence.get("chunk_id"), 18),
                    _truncate(evidence.get("fonte"), 20),
                    _truncate(evidence.get("regra"), 20),
                    _truncate(evidence.get("texto"), 80),
                ]
            )
        flow.append(Spacer(1, 0.2 * cm))
        flow.append(_data_table(rows, col_widths=[3 * cm, 3 * cm, 3 * cm, 8 * cm]))
    return flow


def _section_evidence_summary(data: dict[str, Any], styles: dict[str, ParagraphStyle]) -> list[Any]:
    """Compact table over every evidence row."""
    flow: list[Any] = [Paragraph("Resumo de Evidências", styles["h1"])]
    evidences = data.get("evidences") or []
    if not evidences:
        result_count = len(data.get("source_results") or [])
        if result_count:
            flow.append(
                Paragraph(
                    f"Sem evidências binárias consolidadas. Há {result_count} resultado(s) textual(is) "
                    "registrado(s) em Resultados por Fonte.",
                    styles["body"],
                )
            )
        else:
            flow.append(Paragraph("Sem evidências consolidadas.", styles["body"]))
        return flow

    rows = [["#", "Fonte", "Tipo", "SHA-256 (parcial)", "Coletada em"]]
    for ev in evidences:
        rows.append(
            [
                str(ev.get("id") or "—"),
                ev.get("source") or "—",
                ev.get("content_type") or "—",
                _short_sha(ev.get("sha256")),
                _format_dt(ev.get("created_at")),
            ]
        )
    flow.append(_data_table(rows, col_widths=[1 * cm, 2.4 * cm, 3 * cm, 7.6 * cm, 3 * cm]))
    return flow


def _section_chain_of_custody(data: dict[str, Any], styles: dict[str, ParagraphStyle]) -> list[Any]:
    """One detailed entry per evidence — TSA token, certificate, collector, hash."""
    flow: list[Any] = [Paragraph("Cadeia de Custódia", styles["h1"])]
    evidences = data.get("evidences") or []
    if not evidences:
        flow.append(Paragraph("Sem evidências consolidadas para registrar custódia.", styles["body"]))
        return flow

    for ev in evidences:
        flow.append(Spacer(1, 0.1 * cm))
        flow.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#cccccc")))
        flow.append(Spacer(1, 0.1 * cm))
        flow.append(Paragraph(f"Evidência #{ev.get('id') or '—'} — {ev.get('source') or '—'}", styles["h2"]))
        flow.append(
            _kv_table(
                [
                    ("SHA-256", ev.get("sha256") or "—"),
                    ("Token TSA (RFC 3161)", _truncate_token(ev.get("tsa_token"))),
                    ("TSA — serial do certificado", ev.get("tsa_cert_serial") or "—"),
                    ("TSA — emissor", ev.get("tsa_cert_issuer") or "—"),
                    ("TSA — válido até", _format_dt(ev.get("tsa_cert_not_after"))),
                    ("Status de verificação", ev.get("verification_status") or "—"),
                    ("Coletor", ev.get("collector_name") or "—"),
                    ("Coletada em", _format_dt(ev.get("created_at"))),
                    ("URL de origem", ev.get("source_url") or "—"),
                    ("Caminho no armazenamento", ev.get("storage_path") or "—"),
                ]
            )
        )
    return flow


def _render_evidence_block(
    ev: dict[str, Any],
    styles: dict[str, ParagraphStyle],
    fetcher: FetchBytes,
) -> list[Any]:
    flow: list[Any] = []
    title = f"Evidência #{ev.get('id') or '—'} — {ev.get('source_url') or '—'}"
    flow.append(Paragraph(_truncate(title, 120), styles["body"]))
    flow.append(Paragraph(f"SHA-256: {ev.get('sha256') or '—'}", styles["mono"]))

    content_type = (ev.get("content_type") or "").lower()
    if content_type.startswith("image/"):
        image_flow = _try_embed_image(ev, fetcher)
        if image_flow is not None:
            flow.append(image_flow)
        else:
            flow.append(
                Paragraph(
                    "(Captura indisponível — conteúdo não pôde ser carregado do armazenamento.)",
                    styles["small"],
                )
            )
    flow.append(Spacer(1, 0.3 * cm))
    return flow


def _render_source_result_block(result: dict[str, Any], styles: dict[str, ParagraphStyle]) -> list[Any]:
    raw = result.get("raw_data") or {}
    flow: list[Any] = []
    title = _source_result_title(result)
    flow.append(Paragraph(_truncate(title, 140), styles["body"]))

    metadata = [
        ("Tipo", raw.get("tipo") or raw.get("type") or "—"),
        ("URL", _source_result_url(result)),
        ("Hash do resultado", result.get("content_hash") or "—"),
        ("Coletado em", _format_dt(result.get("collected_at"))),
    ]
    flow.append(_kv_table([(label, str(value or "—")) for label, value in metadata]))

    summary = _source_result_summary(raw)
    if summary:
        flow.append(Paragraph(_truncate(summary, 600), styles["small"]))
    flow.append(Spacer(1, 0.3 * cm))
    return flow


def _try_embed_image(ev: dict[str, Any], fetcher: FetchBytes) -> Image | None:
    storage_path = ev.get("storage_path")
    if not storage_path:
        return None
    try:
        raw = fetcher(storage_path)
    except Exception:  # noqa: BLE001
        return None
    try:
        from PIL import Image as PILImage  # noqa: PLC0415

        with PILImage.open(BytesIO(raw)) as pil:
            pil.load()
            if pil.mode not in ("RGB", "RGBA"):
                pil = pil.convert("RGB")
            width, height = pil.size
            if width > _MAX_IMAGE_WIDTH_PX:
                ratio = _MAX_IMAGE_WIDTH_PX / float(width)
                pil = pil.resize((_MAX_IMAGE_WIDTH_PX, int(height * ratio)))
            out = BytesIO()
            pil.save(out, format="PNG")
            out.seek(0)
    except Exception:  # noqa: BLE001
        return None

    img = Image(out)
    if img.imageWidth > _MAX_IMAGE_PRINT_WIDTH:
        scale = _MAX_IMAGE_PRINT_WIDTH / img.imageWidth
        img.drawWidth = _MAX_IMAGE_PRINT_WIDTH
        img.drawHeight = img.imageHeight * scale
    return img


def _classification_banner(text: str, color: colors.Color, styles: dict[str, ParagraphStyle]) -> Table:
    label = Paragraph(f"<b>CLASSIFICAÇÃO: {text}</b>", styles["banner"])
    table = Table([[label]], colWidths=[16 * cm], rowHeights=[1.6 * cm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), color),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.black),
            ]
        )
    )
    return table


def _kv_table(rows: list[tuple[str, str]]) -> Table:
    table = Table([[k, v] for k, v in rows], colWidths=[5 * cm, 11 * cm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#ECEFF1")),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("BOX", (0, 0), (-1, -1), 0.25, colors.lightgrey),
                ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
            ]
        )
    )
    return table


def _data_table(rows: list[list[str]], col_widths: list[float]) -> Table:
    table = Table(rows, colWidths=col_widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#37474F")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
            ]
        )
    )
    return table


def _group_results_by_source(
    evidences: list[dict[str, Any]],
    source_results: list[dict[str, Any]],
    sources: list[dict[str, Any]],
) -> list[tuple[str, str | None, list[dict[str, Any]], list[dict[str, Any]]]]:
    by_source: dict[str, list[dict[str, Any]]] = {}
    textual_by_source: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for source in sources:
        name = source.get("name")
        if name and name not in order:
            order.append(name)
    for ev in evidences:
        name = ev.get("source") or "(desconhecida)"
        if name not in by_source:
            by_source[name] = []
        if name not in order:
            order.append(name)
        by_source[name].append(ev)
    for result in source_results:
        name = result.get("source") or "(desconhecida)"
        if name not in textual_by_source:
            textual_by_source[name] = []
        if name not in order:
            order.append(name)
        textual_by_source[name].append(result)

    status_lookup = {s.get("name"): s.get("status") for s in sources}
    for result in source_results:
        name = result.get("source")
        if name and name not in status_lookup:
            status_lookup[name] = result.get("status")
    grouped: list[tuple[str, str | None, list[dict[str, Any]], list[dict[str, Any]]]] = []
    for name in order:
        grouped.append((name, status_lookup.get(name), by_source.get(name, []), textual_by_source.get(name, [])))
    return grouped


def _source_result_title(result: dict[str, Any]) -> str:
    raw = result.get("raw_data") or {}
    return str(
        raw.get("title")
        or raw.get("titulo")
        or raw.get("name")
        or raw.get("full_name")
        or raw.get("query")
        or f"Resultado #{result.get('id') or '—'}"
    )


def _source_result_url(result: dict[str, Any]) -> str:
    raw = result.get("raw_data") or {}
    return str(raw.get("url") or raw.get("source_url") or raw.get("link") or "—")


def _source_result_summary(raw: dict[str, Any]) -> str:
    for key in ("snippet", "description", "summary", "text", "conteudo"):
        value = raw.get(key)
        if value:
            return str(value)
    extras = []
    for key in ("data", "date", "tipo", "type"):
        value = raw.get(key)
        if value:
            extras.append(f"{key}: {value}")
    return "; ".join(extras)


def _person_display_name(person: dict[str, Any]) -> str:
    first = person.get("first_name") or ""
    surname = person.get("surname") or ""
    composed = f"{first} {surname}".strip()
    return composed or person.get("full_name_normalized") or "Entidade sem nome"


def _format_link_type(value: Any) -> str:
    labels = {
        "criminoso": "Criminoso / grupo",
        "profissional": "Profissional / organização",
        "social": "Social / coocorrência",
    }
    text = str(value or "").strip()
    return labels.get(text, text or "—")


def _split_summary_paragraphs(text: str) -> list[str]:
    """Break plain summary into PDF paragraphs (double newline or single line blocks)."""
    normalized = (text or "").strip()
    if not normalized:
        return []
    blocks = [block.strip() for block in re.split(r"\n\s*\n", normalized) if block.strip()]
    return blocks if blocks else [normalized]


def _safe(value: Any) -> str:
    return escape(str(value or "—"))


def _format_dt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, datetime):
        return value.strftime("%d/%m/%Y %H:%M:%S UTC")
    return str(value)


def _sort_dt(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    if value is None:
        return ""
    return str(value)


def _short_sha(value: Any) -> str:
    if not value:
        return "—"
    text = str(value)
    return text[:16] + "…" if len(text) > 16 else text


def _truncate(value: Any, limit: int) -> str:
    if not value:
        return "—"
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _truncate_token(token: Any) -> str:
    if not token:
        return "—"
    text = str(token)
    if len(text) <= 64:
        return text
    return f"{text[:32]}…{text[-16:]}"
