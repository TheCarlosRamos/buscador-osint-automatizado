from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any

import structlog
from qdrant_client.http import models

from src.rag.config import settings
from src.rag.db.qdrant_client import get_qdrant_client
from src.rag.services.inference.engine import MAX_CHUNKS_PER_INFERENCE, LinkInferenceEngine
from src.rag.services.llm import DEFAULT_PROJECT_OBJECTIVE, OpenRouterExplainer
from src.rag.services.utils import first_present, source_attribution

logger = structlog.get_logger(__name__)

MAX_TIMELINE_EVENTS = 200


class QdrantDossieRepository:
    """Loads the normalized RAG payloads used to assemble dossier views."""

    def __init__(self, client: Any | None = None) -> None:
        self.client = client or get_qdrant_client()

    def load_chunks(
        self,
        *,
        alvo_id: str,
        collection_name: str,
        limit: int = MAX_CHUNKS_PER_INFERENCE,
        excluded_evidence_ids: list[int] | None = None,
    ) -> list[dict]:
        capped_limit = max(1, min(limit, MAX_CHUNKS_PER_INFERENCE))
        points, _ = self.client.scroll(
            collection_name=collection_name,
            scroll_filter=models.Filter(
                must=[models.FieldCondition(key="alvo_id", match=models.MatchValue(value=alvo_id))]
            ),
            with_payload=True,
            limit=capped_limit,
        )

        chunks = []
        for point in points:
            payload = dict(point.payload or {})
            metadata = payload.get("metadata") or {}
            source_id = payload.get("source_id") or metadata.get("source_id") or metadata.get("scrap_id")
            date_value = first_present(
                payload.get("data_criacao"),
                payload.get("timestamp"),
                metadata.get("data"),
                metadata.get("date"),
                metadata.get("timestamp"),
                metadata.get("collected_at"),
                metadata.get("created_at"),
            )
            chunks.append(
                {
                    "chunk_id": payload.get("chunk_id") or str(point.id),
                    "source_id": source_id,
                    "source_type": payload.get("source_type") or metadata.get("source_type"),
                    "fonte": payload.get("fonte") or metadata.get("fonte") or metadata.get("source"),
                    "data_criacao": date_value,
                    "text": payload.get("text") or payload.get("rag_text") or "",
                    "entities": payload.get("entities", []),
                    "relations": payload.get("relations", []),
                    "metadata": metadata,
                    "chunk_index": payload.get("chunk_index") or metadata.get("chunk_index"),
                    "evidence_ids": metadata.get("evidence_ids") or [],
                }
            )

        if excluded_evidence_ids:
            excluded_set = set(excluded_evidence_ids)
            chunks = [c for c in chunks if not (set(c.get("evidence_ids") or []) & excluded_set)]

        return chunks


class TimelineBuilder:
    """Builds the RF05 chronology from indexed OSINT chunks."""

    def build(self, chunks: list[dict[str, Any]], *, limit: int = MAX_TIMELINE_EVENTS) -> list[dict[str, Any]]:
        events_by_key: dict[str, dict[str, Any]] = {}
        for chunk in chunks:
            event = self._event_from_chunk(chunk)
            key = event["event_id"]
            if key not in events_by_key:
                events_by_key[key] = event
                continue
            events_by_key[key]["chunk_ids"].extend(event["chunk_ids"])
            events_by_key[key]["trechos"].extend(event["trechos"])
            events_by_key[key]["entidades"].extend(event["entidades"])

        events = [self._dedupe_event(event) for event in events_by_key.values()]
        events.sort(key=lambda event: (_date_sort_key(event.get("data")), event.get("fonte") or "", event["event_id"]))
        return events[: max(1, min(limit, MAX_TIMELINE_EVENTS))]

    def _event_from_chunk(self, chunk: dict[str, Any]) -> dict[str, Any]:
        metadata = chunk.get("metadata") or {}
        source_id = chunk.get("source_id")
        data = _normalize_date(chunk.get("data_criacao"))
        title = first_present(
            metadata.get("title"),
            metadata.get("titulo"),
            metadata.get("profile"),
            metadata.get("value"),
        )
        text = _compact_text(chunk.get("text") or "")
        key_material = "|".join(
            [
                str(data or "sem-data"),
                str(chunk.get("fonte") or ""),
                str(source_id or ""),
                str(title or ""),
                text[:120],
            ]
        )
        event_id = hashlib.sha256(key_material.encode("utf-8")).hexdigest()[:16]
        return {
            "event_id": event_id,
            "data": data,
            "fonte": chunk.get("fonte"),
            "source_id": source_id,
            "source_type": chunk.get("source_type"),
            "url": first_present(metadata.get("url"), metadata.get("source_url"), metadata.get("link")),
            "titulo": title,
            "descricao": text[:500],
            "chunk_ids": [chunk.get("chunk_id")] if chunk.get("chunk_id") else [],
            "trechos": [text[:500]] if text else [],
            "entidades": _serialize_entities(chunk.get("entities", [])),
        }

    def _dedupe_event(self, event: dict[str, Any]) -> dict[str, Any]:
        event["chunk_ids"] = _dedupe_keep_order(event["chunk_ids"])
        event["trechos"] = _dedupe_keep_order(event["trechos"])[:3]
        event["entidades"] = _dedupe_entities(event["entidades"])
        return event


class DossieCompiler:
    """Compiles RAG findings into the structured RF05 dossier payload."""

    def __init__(
        self,
        *,
        repository: QdrantDossieRepository | None = None,
        engine: LinkInferenceEngine | None = None,
        timeline_builder: TimelineBuilder | None = None,
        explainer: OpenRouterExplainer | None = None,
    ) -> None:
        self.repository = repository or QdrantDossieRepository()
        self.engine = engine or LinkInferenceEngine(client=self.repository.client)
        self.timeline_builder = timeline_builder or TimelineBuilder()
        self.explainer = explainer or OpenRouterExplainer()

    async def compile(
        self,
        *,
        alvo_id: str,
        inquiry_id: int,
        target_entity_id: str | None = None,
        target_name: str | None = None,
        threshold: float = 0.5,
        limit: int = 1000,
        include_explanations: bool = True,
        include_post_explanations: bool = True,
        include_summary: bool = True,
        post_explanation_limit: int | None = None,
        objective: str = DEFAULT_PROJECT_OBJECTIVE,
        excluded_evidence_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        collection_name = f"inquiry_{inquiry_id}_{alvo_id}"
        capped_limit = max(1, min(limit, MAX_CHUNKS_PER_INFERENCE))
        chunks = self.repository.load_chunks(
            alvo_id=alvo_id,
            collection_name=collection_name,
            limit=capped_limit,
            excluded_evidence_ids=excluded_evidence_ids or [],
        )
        links = self.engine.infer_links(
            alvo_id=alvo_id,
            collection_name=collection_name,
            target_entity_id=target_entity_id,
            target_name=target_name,
            threshold=threshold,
            limit=capped_limit,
        )

        resumo_llm = await self._build_summary(
            alvo_id=alvo_id,
            chunks=chunks,
            links=links,
            include_summary=include_summary,
            objective=objective,
            target_name=target_name,
        )

        if include_explanations:
            links = [await self._with_explanation(alvo_id=alvo_id, link=link, objective=objective) for link in links]
        timeline = self.timeline_builder.build(chunks)
        postagens = await self._build_postagens(
            alvo_id=alvo_id,
            chunks=chunks,
            include_explanations=include_post_explanations,
            limit=post_explanation_limit,
            objective=objective,
        )
        logger.info(
            "dossie_compiled",
            alvo_id=alvo_id,
            inquiry_id=inquiry_id,
            total_chunks=len(chunks),
            total_vinculos=len(links),
            total_eventos=len(timeline),
            total_postagens=len(postagens),
        )
        return {
            "alvo": self._target_summary(
                alvo_id=alvo_id,
                chunks=chunks,
                target_entity_id=target_entity_id,
                target_name=target_name,
            ),
            "inquiry_id": inquiry_id,
            "collection_name": collection_name,
            "objetivo_projeto": objective,
            "resumo": {
                "total_chunks": len(chunks),
                "total_fontes": len({chunk.get("fonte") for chunk in chunks if chunk.get("fonte")}),
                "total_vinculos": len(links),
                "total_eventos_timeline": len(timeline),
                "total_postagens": len(postagens),
                "total_postagens_com_explicacao_llm": sum(
                    1 for post in postagens if post.get("explicacao_llm", {}).get("status") == "ok"
                ),
            },
            "vinculos": links,
            "resumo_llm": resumo_llm,
            "postagens": postagens,
            "timeline": timeline,
            "observacoes": [
                "As explicacoes por LLM sao geradas via OpenRouter e servem apenas para apoio a revisao humana.",
                "A existencia dos vinculos e determinada por regras deterministicas de RAG/NER, nao pelo LLM.",
            ],
        }

    async def _with_explanation(self, *, alvo_id: str, link: dict[str, Any], objective: str) -> dict[str, Any]:
        enriched = dict(link)
        try:
            enriched["explicacao_llm"] = await self.explainer.explain_link(
                alvo_id=alvo_id,
                link=link,
                objective=objective,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("llm_explanation_failed", alvo_id=alvo_id, pessoa_id=link.get("pessoa_id"), error=str(exc))
            enriched["explicacao_llm"] = {
                "status": "unavailable",
                "generated_by": self._explainer_provider(),
                "model": getattr(self.explainer, "model_name", None),
                "is_ai_generated": True,
                "text": "Explicacao LLM indisponivel no momento; consulte as evidencias e regras deterministicas.",
                "source_chunk_ids": [
                    evidence.get("chunk_id") for evidence in link.get("evidencias", []) if evidence.get("chunk_id")
                ],
                "error": exc.__class__.__name__,
            }
        return enriched

    async def _build_summary(
        self,
        *,
        alvo_id: str,
        chunks: list[dict[str, Any]],
        links: list[dict[str, Any]],
        include_summary: bool,
        objective: str,
        target_name: str | None = None,
    ) -> dict[str, Any] | None:
        if not include_summary:
            return None
        if not chunks and not links:
            return {
                "status": "skipped",
                "generated_by": self._explainer_provider(),
                "model": getattr(self.explainer, "model_name", None),
                "is_ai_generated": False,
                "text": (
                    "Nao ha trechos indexados nem vinculos inferidos para este alvo; "
                    "o resumo executivo depende de dados RAG previamente ingeridos."
                ),
                "source_chunk_ids": [],
            }
        try:
            return await self.explainer.summarize_dossier(
                alvo_id=alvo_id,
                chunks=chunks,
                links=links,
                objective=objective,
                target_name=target_name,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "llm_dossier_summary_failed",
                alvo_id=alvo_id,
                error_class=exc.__class__.__name__,
                error=str(exc) or repr(exc),
            )
            return {
                "status": "unavailable",
                "generated_by": self._explainer_provider(),
                "model": getattr(self.explainer, "model_name", None),
                "is_ai_generated": False,
                "text": "Resumo LLM indisponivel no momento; consulte vinculos, timeline e evidencias.",
                "source_chunk_ids": [str(chunk["chunk_id"]) for chunk in chunks if chunk.get("chunk_id")],
                "error": exc.__class__.__name__,
            }

    async def _build_postagens(
        self,
        *,
        alvo_id: str,
        chunks: list[dict[str, Any]],
        include_explanations: bool,
        limit: int | None,
        objective: str,
    ) -> list[dict[str, Any]]:
        capped_limit = max(0, min(limit if limit is not None else settings.LLM_POST_EXPLANATION_LIMIT, 50))
        postagens = [self._postagem_from_chunk(chunk) for chunk in chunks if chunk.get("text")]
        postagens.sort(key=self._postagem_sort_key)

        if not include_explanations or capped_limit == 0:
            return postagens

        explainable_by_chunk = {post["chunk_id"]: post for post in postagens[:capped_limit]}
        for chunk in chunks:
            chunk_id = chunk.get("chunk_id")
            if chunk_id not in explainable_by_chunk:
                continue
            source_attribution = explainable_by_chunk[chunk_id]["source_attribution"]
            chunk_with_attribution = {**chunk, "source_attribution": source_attribution}
            explainable_by_chunk[chunk_id]["explicacao_llm"] = await self._explain_post(
                alvo_id=alvo_id,
                chunk=chunk_with_attribution,
                objective=objective,
            )
        return postagens

    def _postagem_from_chunk(self, chunk: dict[str, Any]) -> dict[str, Any]:
        metadata = chunk.get("metadata") or {}
        text = _compact_text(chunk.get("text") or "")
        chunk_attribution = source_attribution(chunk)
        return {
            "chunk_id": chunk.get("chunk_id"),
            "source_id": chunk.get("source_id"),
            "source_type": chunk.get("source_type"),
            "fonte": chunk.get("fonte"),
            "usuario_rede_social": chunk_attribution["usuario"],
            "data": _normalize_date(chunk.get("data_criacao")),
            "url": first_present(metadata.get("url"), metadata.get("source_url"), metadata.get("link")),
            "titulo": first_present(metadata.get("title"), metadata.get("titulo"), metadata.get("profile")),
            "texto": text,
            "entidades": _serialize_entities(chunk.get("entities", [])),
            "source_attribution": chunk_attribution,
        }

    async def _explain_post(self, *, alvo_id: str, chunk: dict[str, Any], objective: str) -> dict[str, Any]:
        try:
            return await self.explainer.explain_post(alvo_id=alvo_id, chunk=chunk, objective=objective)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "llm_post_explanation_failed",
                alvo_id=alvo_id,
                chunk_id=chunk.get("chunk_id"),
                error=str(exc),
            )
            return {
                "status": "unavailable",
                "generated_by": self._explainer_provider(),
                "model": getattr(self.explainer, "model_name", None),
                "is_ai_generated": True,
                "text": (
                    "Explicacao LLM da postagem indisponivel no momento; consulte o texto coletado e seus metadados."
                ),
                "source_chunk_ids": [chunk.get("chunk_id")] if chunk.get("chunk_id") else [],
                "source_attribution": chunk.get("source_attribution") or source_attribution(chunk),
                "error": exc.__class__.__name__,
            }

    def _explainer_provider(self) -> str:
        return str(getattr(self.explainer, "provider_name", "openrouter"))

    def _postagem_sort_key(self, post: dict[str, Any]) -> tuple[tuple[int, datetime | str], str, str]:
        return (_date_sort_key(post.get("data")), post.get("fonte") or "", str(post.get("chunk_id") or ""))

    def _target_summary(
        self,
        *,
        alvo_id: str,
        chunks: list[dict[str, Any]],
        target_entity_id: str | None,
        target_name: str | None,
    ) -> dict[str, Any]:
        matching_entities = []
        normalized_name = _normalize_text(target_name) if target_name else None
        for chunk in chunks:
            for entity in chunk.get("entities", []):
                if target_entity_id and entity.get("entity_id") == target_entity_id:
                    matching_entities.append(entity)
                elif normalized_name and _normalize_text(entity.get("name")) == normalized_name:
                    matching_entities.append(entity)

        names = _dedupe_keep_order([entity.get("name") for entity in matching_entities if entity.get("name")])
        return {
            "alvo_id": alvo_id,
            "target_entity_id": target_entity_id,
            "nome": target_name or (names[0] if names else None),
            "aliases": names[1:],
        }


def _normalize_date(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat()
    if value in (None, ""):
        return None
    return str(value)


def _date_sort_key(value: str | None) -> tuple[int, datetime | str]:
    if not value:
        return (1, "")
    normalized = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(UTC).replace(tzinfo=None)
        return (0, parsed)
    except ValueError:
        return (0, value)


def _compact_text(text: str) -> str:
    return " ".join(text.split())


def _normalize_text(value: Any) -> str:
    return " ".join(str(value or "").lower().split())


def _serialize_entities(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"entity_id": entity.get("entity_id"), "name": entity.get("name"), "type": entity.get("type")}
        for entity in entities
        if entity.get("entity_id") or entity.get("name")
    ]


def _dedupe_entities(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = set()
    deduped = []
    for entity in entities:
        key = (entity.get("entity_id"), entity.get("name"), entity.get("type"))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(entity)
    return deduped


def _dedupe_keep_order(values: list[Any]) -> list[Any]:
    seen = set()
    deduped = []
    for value in values:
        if value in (None, "") or value in seen:
            continue
        seen.add(value)
        deduped.append(value)
    return deduped
