"""Gera o relatorio de status do projeto em PDF (3 paginas, em portugues)."""
from __future__ import annotations

import io
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

OUT_DIR = Path(__file__).parent
PDF_PATH = OUT_DIR / "Relatorio_Status_Projeto.pdf"

PAGE_W, PAGE_H = A4
MARGIN_X = 1.6 * cm

C_PRIMARY = HexColor("#1565C0")
C_ACCENT = HexColor("#E65100")
C_OK = HexColor("#2E7D32")
C_WARN = HexColor("#F9A825")
C_MUTED = HexColor("#546E7A")
C_BG = HexColor("#ECEFF1")
C_TEXT = HexColor("#102027")


def _chart_epics_bar(epic_stats: list[tuple[str, int, int]]) -> io.BytesIO:
    fig, ax = plt.subplots(figsize=(7.2, 3.2), dpi=200)
    names = [e[0] for e in epic_stats]
    done = [e[1] for e in epic_stats]
    pending = [e[2] for e in epic_stats]
    y_pos = range(len(names))
    ax.barh(y_pos, done, color="#2E7D32", label="Concluido")
    ax.barh(y_pos, pending, left=done, color="#CFD8DC", label="Pendente")
    for i, (d, p) in enumerate(zip(done, pending)):
        total = d + p
        if total:
            ax.text(total + 0.15, i, f"{d}/{total}", va="center", fontsize=9, color="#37474F")
    ax.set_yticks(list(y_pos))
    ax.set_yticklabels(names, fontsize=10)
    ax.invert_yaxis()
    ax.set_xlabel("Issues", fontsize=9)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(axis="x", labelsize=8)
    ax.legend(loc="lower right", frameon=False, fontsize=9)
    ax.set_xlim(0, max(d + p for d, p in zip(done, pending)) + 1.5)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", transparent=True)
    plt.close(fig)
    buf.seek(0)
    return buf


def _diagram_in_progress() -> io.BytesIO:
    fig, ax = plt.subplots(figsize=(7.2, 3.4), dpi=200)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 6)
    ax.axis("off")

    stages = [
        ("Crawlers", "#FF9800", "PR #49\nSocial/Legal"),
        ("Backend",  "#4CAF50", "PR #43 Assinatura\nPR #52 Kafka"),
        ("Database", "#2196F3", "PR #60\nVector/Graph"),
        ("SIEM",     "#9C27B0", "Wazuh deployed\n(#30/#31/#83)"),
    ]
    box_w, box_h = 2.1, 2.3
    gap = 0.25
    total_w = len(stages) * box_w + (len(stages) - 1) * gap
    x0 = (10 - total_w) / 2
    y0 = 1.9
    for i, (title, color, content) in enumerate(stages):
        x = x0 + i * (box_w + gap)
        box = FancyBboxPatch(
            (x, y0), box_w, box_h,
            boxstyle="round,pad=0.04,rounding_size=0.12",
            linewidth=1.2, edgecolor=color, facecolor=color + "22",
        )
        ax.add_patch(box)
        ax.text(x + box_w / 2, y0 + box_h - 0.35, title,
                ha="center", va="center", fontsize=11, fontweight="bold", color=color)
        ax.text(x + box_w / 2, y0 + box_h / 2 - 0.25, content,
                ha="center", va="center", fontsize=8.5, color="#37474F")
        if i < len(stages) - 1:
            arrow = FancyArrowPatch(
                (x + box_w, y0 + box_h / 2),
                (x + box_w + gap, y0 + box_h / 2),
                arrowstyle="->", mutation_scale=14, color="#78909C", linewidth=1.3,
            )
            ax.add_patch(arrow)

    ax.text(5, 5.5, "PRs abertos — em revisao", ha="center", va="center",
            fontsize=12, fontweight="bold", color="#102027")
    ax.text(5, 0.9, "Fluxo: dados coletados -> processados -> persistidos -> monitorados",
            ha="center", va="center", fontsize=9, color="#546E7A", style="italic")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", transparent=True)
    plt.close(fig)
    buf.seek(0)
    return buf


def _diagram_roadmap() -> io.BytesIO:
    fig, ax = plt.subplots(figsize=(7.6, 3.8), dpi=200)
    ax.set_xlim(0, 15)
    ax.set_ylim(0, 8)
    ax.axis("off")

    sprints = [
        {
            "title": "Sprint atual",
            "color": "#1565C0",
            "items": [
                "API FastAPI (#16)",
                "Geracao de PDF (#17)",
                "Auth (#13)",
                "Fila Celery (#25)",
                "Schema PostgreSQL (#26)",
            ],
        },
        {
            "title": "Proxima sprint",
            "color": "#E65100",
            "items": [
                "Orquestracao dossie (#21)",
                "UI geracao dossie (#14)",
                "Busca de dossies (#15)",
                "Workers + scaling (#23)",
                "Busca semantica RAG (#32)",
            ],
        },
        {
            "title": "Integracao final",
            "color": "#2E7D32",
            "items": [
                "Proxy / VPN (#24)",
                "Kafka eventos (#18)",
                "NER com spaCy (#53)",
                "Branch protection (#40)",
                "Agentes Wazuh em workers (#97)",
            ],
        },
    ]
    col_w = 4.6
    gap = 0.3
    x0 = (15 - (len(sprints) * col_w + (len(sprints) - 1) * gap)) / 2
    y_top = 6.8
    y_bot = 0.4
    for i, s in enumerate(sprints):
        x = x0 + i * (col_w + gap)
        header = FancyBboxPatch(
            (x, y_top - 0.8), col_w, 0.8,
            boxstyle="round,pad=0.02,rounding_size=0.1",
            linewidth=0, facecolor=s["color"],
        )
        ax.add_patch(header)
        ax.text(x + col_w / 2, y_top - 0.4, s["title"],
                ha="center", va="center", fontsize=11, fontweight="bold", color="white")
        body = FancyBboxPatch(
            (x, y_bot), col_w, y_top - 0.85 - y_bot,
            boxstyle="round,pad=0.02,rounding_size=0.1",
            linewidth=1, edgecolor=s["color"], facecolor=s["color"] + "18",
        )
        ax.add_patch(body)
        body_top = y_top - 1.1
        line_h = 0.7
        for j, item in enumerate(s["items"]):
            ax.text(x + 0.2, body_top - j * line_h - 0.2, f"• {item}",
                    ha="left", va="top", fontsize=8.8, color="#102027")
        if i < len(sprints) - 1:
            arrow = FancyArrowPatch(
                (x + col_w + 0.02, (y_top + y_bot) / 2),
                (x + col_w + gap - 0.02, (y_top + y_bot) / 2),
                arrowstyle="->", mutation_scale=16, color="#607D8B", linewidth=1.5,
            )
            ax.add_patch(arrow)

    ax.text(7.5, 7.6, "Roadmap — proximas entregas",
            ha="center", va="center", fontsize=12, fontweight="bold", color="#102027")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", transparent=True)
    plt.close(fig)
    buf.seek(0)
    return buf


STYLES = getSampleStyleSheet()


def _style(name: str, **kwargs) -> ParagraphStyle:
    return ParagraphStyle(name, parent=STYLES["BodyText"], **kwargs)


BODY = _style("body", fontName="Helvetica", fontSize=9.5, leading=13, textColor=C_TEXT)
BODY_SM = _style("body_sm", fontName="Helvetica", fontSize=8.8, leading=12, textColor=C_TEXT)


def draw_header(c: Canvas, page_num: int, subtitle: str) -> float:
    c.setFillColor(C_PRIMARY)
    c.rect(0, PAGE_H - 2.2 * cm, PAGE_W, 2.2 * cm, stroke=0, fill=1)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(MARGIN_X, PAGE_H - 1.1 * cm, "Buscador OSINT Automatizado")
    c.setFont("Helvetica", 10)
    c.drawString(MARGIN_X, PAGE_H - 1.7 * cm, "Relatorio de Status — EPS 2026.1 / Grupo 1")
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(PAGE_W - MARGIN_X, PAGE_H - 1.1 * cm, subtitle)
    c.setFont("Helvetica", 9)
    c.drawRightString(PAGE_W - MARGIN_X, PAGE_H - 1.7 * cm, f"Pagina {page_num} de 3  •  24/04/2026")
    return PAGE_H - 2.6 * cm


def draw_footer(c: Canvas) -> None:
    c.setFillColor(C_MUTED)
    c.setFont("Helvetica-Oblique", 7.5)
    c.drawCentredString(
        PAGE_W / 2, 0.8 * cm,
        "FCTE-UNB-EPS5 • buscador-osint-automatizado-eps_2026_1_grupo_1 • Gerado automaticamente",
    )
    c.setStrokeColor(C_BG)
    c.setLineWidth(0.5)
    c.line(MARGIN_X, 1.15 * cm, PAGE_W - MARGIN_X, 1.15 * cm)


def draw_section_title(c: Canvas, y: float, text: str, color=C_PRIMARY) -> float:
    c.setFillColor(color)
    c.rect(MARGIN_X, y - 0.45 * cm, 0.12 * cm, 0.5 * cm, stroke=0, fill=1)
    c.setFillColor(C_TEXT)
    c.setFont("Helvetica-Bold", 12.5)
    c.drawString(MARGIN_X + 0.3 * cm, y - 0.35 * cm, text)
    return y - 0.95 * cm


def draw_paragraph(c: Canvas, y: float, text: str, style=BODY,
                   left=None, width=None) -> float:
    left = left if left is not None else MARGIN_X
    width = width if width is not None else PAGE_W - 2 * MARGIN_X
    para = Paragraph(text, style)
    w, h = para.wrap(width, 2000)
    para.drawOn(c, left, y - h)
    return y - h - 0.15 * cm


def draw_kpi_row(c: Canvas, y: float, kpis: list[tuple[str, str, HexColor]]) -> float:
    box_w = (PAGE_W - 2 * MARGIN_X - (len(kpis) - 1) * 0.3 * cm) / len(kpis)
    for i, (value, label, color) in enumerate(kpis):
        x = MARGIN_X + i * (box_w + 0.3 * cm)
        c.setFillColor(color)
        c.roundRect(x, y - 1.6 * cm, box_w, 1.6 * cm, 4, stroke=0, fill=1)
        c.setFillColor(white)
        c.setFont("Helvetica-Bold", 20)
        c.drawCentredString(x + box_w / 2, y - 0.85 * cm, value)
        c.setFont("Helvetica", 8.5)
        c.drawCentredString(x + box_w / 2, y - 1.35 * cm, label)
    return y - 1.8 * cm


def draw_bullets(c: Canvas, y: float, items: list[str], style=BODY_SM,
                 left=None, width=None, bullet_color=C_OK) -> float:
    left = left if left is not None else MARGIN_X
    width = width if width is not None else PAGE_W - 2 * MARGIN_X
    for item in items:
        c.setFillColor(bullet_color)
        c.circle(left + 0.12 * cm, y - 0.25 * cm, 0.08 * cm, stroke=0, fill=1)
        para = Paragraph(item, style)
        w, h = para.wrap(width - 0.5 * cm, 2000)
        para.drawOn(c, left + 0.4 * cm, y - h)
        y -= max(h, 0.4 * cm) + 0.06 * cm
    return y - 0.1 * cm


def draw_image(c: Canvas, img_buf: io.BytesIO, x: float, y: float,
               w: float, h: float) -> None:
    from reportlab.lib.utils import ImageReader
    c.drawImage(ImageReader(img_buf), x, y, width=w, height=h, mask="auto")


def page_1_done(c: Canvas) -> None:
    y = draw_header(c, 1, "O que foi entregue")
    y = draw_paragraph(
        c, y,
        "Este relatorio apresenta o estado atual do desenvolvimento do Buscador OSINT, "
        "desenvolvido pela disciplina de Engenharia de Produto de Software (FGA0316) em parceria "
        "com a PCDF. A pagina 1 consolida as entregas ja concluidas; a pagina 2 apresenta o "
        "trabalho em andamento; a pagina 3 descreve o roadmap das proximas entregas.",
        BODY,
    )
    y -= 0.2 * cm

    y = draw_kpi_row(c, y, [
        ("12", "PRs merged", C_OK),
        ("10", "Issues concluidas", C_PRIMARY),
        ("5",  "PRs em revisao", C_ACCENT),
        ("26", "Issues abertas", C_MUTED),
    ])

    y = draw_section_title(c, y, "Distribuicao de issues por epic")
    chart = _chart_epics_bar([
        ("Backend",       1, 7),
        ("Frontend",      2, 3),
        ("Web Crawlers",  1, 4),
        ("Database",      2, 2),
        ("RAG",           2, 3),
        ("SIEM",          3, 1),
        ("CI/CD + Infra", 2, 2),
    ])
    draw_image(c, chart, MARGIN_X, y - 5.4 * cm, PAGE_W - 2 * MARGIN_X, 5.2 * cm)
    y -= 5.7 * cm

    y = draw_section_title(c, y, "Entregas concluidas", color=C_OK)
    y = draw_bullets(c, y, [
        "<b>Infra/CI-CD:</b> pipeline GitHub Actions com Ruff, Bandit, Safety, pytest e cobertura (#3).",
        "<b>Infra:</b> agentes Claude/Cursor e secops-reviewer configurados (#1, PR #38, PR #44).",
        "<b>Infra:</b> fila Celery + Redis com AOF e integracao com Vault (PR #35, PR #36, PR #46).",
        "<b>Frontend:</b> bootstrap (HTTP client, Nginx reverse proxy, dev server) (#12, PR #47).",
        "<b>Frontend:</b> Design System — biblioteca de componentes, tema e tokens (#39, PR #45).",
        "<b>Database:</b> storage de imagens via SeaweedFS e de dossies/PDFs com lifecycle (#27, #28, PR #51).",
        "<b>RAG:</b> modulo base configurado (Poetry + estrutura) e fluxo de ingestao assincrona com embeddings + Qdrant (#37, #41, PR #42, PR #48).",
        "<b>Backend ETL (Grupo 1):</b> pipeline Extract/Transform/Load completo para dados coletados (#19, PR #58).",
        "<b>Crawlers:</b> epico de Web Crawlers concluido em nivel de epic (#8 fechado).",
    ], bullet_color=C_OK)

    draw_footer(c)
    c.showPage()


def page_2_in_progress(c: Canvas) -> None:
    y = draw_header(c, 2, "O que esta em andamento")

    y = draw_paragraph(
        c, y,
        "Atualmente ha <b>5 Pull Requests abertos</b> em revisao e varias issues em execucao "
        "paralela distribuidas entre os grupos. O diagrama abaixo mostra como esses PRs se "
        "encaixam no pipeline da aplicacao — da coleta de dados a observabilidade.",
        BODY,
    )
    y -= 0.2 * cm

    diag = _diagram_in_progress()
    draw_image(c, diag, MARGIN_X, y - 6.0 * cm, PAGE_W - 2 * MARGIN_X, 5.8 * cm)
    y -= 6.3 * cm

    y = draw_section_title(c, y, "Pull Requests em revisao", color=C_ACCENT)
    y = draw_bullets(c, y, [
        "<b>PR #43 — Backend (Grupo 16):</b> camada de assinatura (timestamps ICP-Brasil, hash SHA-256, deteccao de adulteracao).",
        "<b>PR #49 — Crawlers (Grupo 26):</b> scrapers modulares para redes sociais e fontes juridicas.",
        "<b>PRs SIEM (Grupo 32 / cross-grupo):</b> emissor de alerta no lockout (#83), stack Wazuh + regras 100001-100005 (#30), documentacao reconciliada (#31).",
        "<b>PR #52 — Backend (Grupo 15):</b> setup do Kafka em modo KRaft para notificacoes assincronas.",
        "<b>PR #60 — Database (Grupo 11):</b> integracao de bancos vetorial e de grafo para analise OSINT.",
    ], bullet_color=C_ACCENT)

    y -= 0.1 * cm
    y = draw_section_title(c, y, "Issues ativas em paralelo", color=C_PRIMARY)
    y = draw_bullets(c, y, [
        "<b>Backend #16:</b> API FastAPI — scaffold, roteamento, health endpoints e OpenAPI.",
        "<b>Backend #17:</b> geracao de PDFs estruturados com cadeia de custodia.",
        "<b>Frontend #13:</b> sistema de autenticacao e rotas protegidas.",
        "<b>Crawlers #25:</b> infraestrutura Celery + Redis com backup, retry e DLQ.",
    ], bullet_color=C_PRIMARY)

    draw_footer(c)
    c.showPage()


def page_3_next(c: Canvas) -> None:
    y = draw_header(c, 3, "Proximos passos")

    y = draw_paragraph(
        c, y,
        "O roadmap esta organizado em tres janelas: a <b>sprint atual</b>, focada em consolidar "
        "as camadas de base (API, autenticacao, fila e schema); a <b>proxima sprint</b>, que "
        "integra UI, orquestracao e busca semantica; e a <b>fase de integracao final</b>, que "
        "cobre seguranca, observabilidade e resiliencia.",
        BODY,
    )
    y -= 0.2 * cm

    diag = _diagram_roadmap()
    draw_image(c, diag, MARGIN_X, y - 6.8 * cm, PAGE_W - 2 * MARGIN_X, 6.6 * cm)
    y -= 7.0 * cm

    y = draw_section_title(c, y, "Marcos planejados", color=C_ACCENT)
    y = draw_bullets(c, y, [
        "<b>Integracao end-to-end:</b> Frontend -> API -> Celery -> Crawlers -> ETL -> PostgreSQL/MinIO -> PDF assinado.",
        "<b>Seguranca e conformidade:</b> branch protection com rulesets (#40), assinatura ICP-Brasil, agentes Wazuh em workers (#97).",
        "<b>Enriquecimento OSINT:</b> NER com spaCy (#53), parsing de nomes brasileiros (#55), dedup global de pessoas (#54), confidence scores no UI (#56).",
        "<b>RAG avancado:</b> busca semantica com LLM sobre dossies (#32) e integracao NER + Qdrant (#59).",
    ], bullet_color=C_ACCENT)

    y -= 0.05 * cm
    y = draw_section_title(c, y, "Riscos e pontos de atencao", color=C_WARN)
    y = draw_bullets(c, y, [
        "Issue critica <b>#40</b> (branch protection) ainda aberta — politicas de review precisam ser formalizadas.",
        "Issue <b>#26</b> (schema PostgreSQL + audit log) bloqueia a evolucao completa do backend de metadados.",
        "Issue <b>#24</b> (rotacao de IP/proxy VPN) e pre-requisito para crawlers escalarem com anonimato.",
    ], bullet_color=C_WARN)

    draw_footer(c)
    c.showPage()


def main() -> None:
    c = Canvas(str(PDF_PATH), pagesize=A4)
    c.setTitle("Buscador OSINT — Relatorio de Status")
    c.setAuthor("FCTE-UNB-EPS5 / Grupo 1")
    page_1_done(c)
    page_2_in_progress(c)
    page_3_next(c)
    c.save()
    print(f"PDF gerado: {PDF_PATH}")


if __name__ == "__main__":
    main()
