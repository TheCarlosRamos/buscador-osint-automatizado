"""Normalize LLM output for PDF and dossier display (ReportLab does not render Markdown)."""

from __future__ import annotations

import re

# ReportLab Paragraph accepts a tiny HTML subset; we strip Markdown instead.
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_HEADER_RE = re.compile(r"^#{1,6}\s+", re.MULTILINE)
_BULLET_RE = re.compile(r"^[\-*]\s+", re.MULTILINE)


def plain_text_from_llm_output(text: str) -> str:
    """Convert common Markdown patterns to plain text suitable for PDF paragraphs."""
    cleaned = (text or "").strip()
    if not cleaned:
        return cleaned

    def _bold_replace(match: re.Match[str]) -> str:
        return match.group(1) or match.group(2) or ""

    cleaned = _BOLD_RE.sub(_bold_replace, cleaned)
    cleaned = _HEADER_RE.sub("", cleaned)
    cleaned = _BULLET_RE.sub("", cleaned)
    cleaned = cleaned.replace("**", "").replace("__", "")
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()
