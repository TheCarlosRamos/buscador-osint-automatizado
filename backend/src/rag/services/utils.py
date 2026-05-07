"""Shared utility functions for the RAG services layer.

Centralises helpers used by both the dossier compiler and the LLM
explainer so they stay in sync and don't diverge over time.
"""

from __future__ import annotations

from typing import Any

SOCIAL_SOURCES = {"instagram", "facebook", "x", "twitter", "tiktok", "linkedin"}


def first_present(*values: Any) -> Any:
    """Return the first non-None, non-empty value."""
    for value in values:
        if value not in (None, ""):
            return value
    return None


def normalize_social_user(value: Any, fonte: str) -> str | None:
    """Normalise a social-media username (add ``@`` prefix when missing)."""
    if value in (None, ""):
        return None
    user = str(value).strip()
    if user.startswith(("http://", "https://")):
        user = user.rstrip("/").split("/")[-1]
    if fonte.lower() in SOCIAL_SOURCES and user and not user.startswith("@"):
        return f"@{user}"
    return user


def source_attribution(chunk: dict[str, Any]) -> dict[str, Any]:
    """Build a source-attribution dict from a chunk payload.

    Used by the dossier compiler (postagens) and the LLM explainer
    (prompt context) so both consumers produce identical attribution
    metadata.
    """
    metadata = chunk.get("metadata") or {}
    fonte = str(chunk.get("fonte") or metadata.get("fonte") or metadata.get("source") or "fonte desconhecida")
    usuario = first_present(
        chunk.get("usuario_rede_social"),
        metadata.get("usuario_rede_social"),
        metadata.get("username"),
        metadata.get("handle"),
        metadata.get("user"),
        metadata.get("author_username"),
        metadata.get("screen_name"),
        metadata.get("profile"),
        metadata.get("author"),
    )
    usuario = normalize_social_user(usuario, fonte)
    url = first_present(
        metadata.get("url"),
        metadata.get("source_url"),
        metadata.get("link"),
        metadata.get("profile_url"),
    )
    descricao = f"usuario {usuario} do {fonte}" if usuario else f"fonte {fonte}"
    return {
        "fonte": fonte,
        "usuario": usuario,
        "url": url,
        "source_id": chunk.get("source_id") or metadata.get("source_id") or metadata.get("scrap_id"),
        "chunk_id": chunk.get("chunk_id") or metadata.get("chunk_id"),
        "descricao": descricao,
    }
