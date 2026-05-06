from typing import Any

import structlog
from qdrant_client.http import models

from src.rag.db.qdrant_client import get_qdrant_client
from src.rag.services.inference.rules import LinkInferenceRules
from src.rag.services.inference.scoring import calculate_link_score, passes_threshold

logger = structlog.get_logger(__name__)

MAX_CHUNKS_PER_INFERENCE = 5000
MAX_EVIDENCE_PER_CANDIDATE = 5


class LinkInferenceEngine:
    """Infers RF06 links from Qdrant payloads without using an LLM."""

    def __init__(self, client: Any | None = None, rules: LinkInferenceRules | None = None) -> None:
        self.client = client or get_qdrant_client()
        self.rules = rules or LinkInferenceRules()

    def infer_links(
        self,
        *,
        alvo_id: str,
        collection_name: str,
        target_entity_id: str | None = None,
        target_name: str | None = None,
        threshold: float = 0.5,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        capped_limit = max(1, min(limit, MAX_CHUNKS_PER_INFERENCE))
        chunks = self._load_chunks(alvo_id=alvo_id, collection_name=collection_name, limit=capped_limit)
        raw_candidates = self.rules.evaluate(chunks, target_entity_id=target_entity_id, target_name=target_name)
        links = [self._serialize_candidate(candidate) for candidate in raw_candidates.values()]
        filtered = [link for link in links if passes_threshold(link["score_vinculo"], threshold)]
        filtered.sort(key=lambda item: (-item["score_vinculo"], item["pessoa_id"]))
        logger.info("links_inferred", alvo_id=alvo_id, total_candidates=len(links), total_links=len(filtered))
        return filtered

    def _load_chunks(self, *, alvo_id: str, collection_name: str, limit: int) -> list[dict[str, Any]]:
        points, _ = self.client.scroll(
            collection_name=collection_name,
            scroll_filter=models.Filter(
                must=[models.FieldCondition(key="alvo_id", match=models.MatchValue(value=alvo_id))]
            ),
            with_payload=True,
            limit=limit,
        )

        chunks = []
        for point in points:
            payload = dict(point.payload or {})
            metadata = payload.get("metadata") or {}
            chunks.append(
                {
                    "chunk_id": payload.get("chunk_id") or str(point.id),
                    "source_id": payload.get("source_id"),
                    "source_type": payload.get("source_type"),
                    "text": payload.get("text", ""),
                    "entities": payload.get("entities", []),
                    "relations": payload.get("relations", []),
                    "fonte": payload.get("fonte") or metadata.get("fonte"),
                    "data_criacao": payload.get("data_criacao") or metadata.get("date") or metadata.get("data"),
                }
            )
        return chunks

    def _serialize_candidate(self, candidate: dict[str, Any]) -> dict[str, Any]:
        rule_hits = candidate["rule_hits"]
        fontes = sorted(fonte for fonte in candidate["fontes_distintas"] if fonte)
        return {
            "pessoa_id": candidate["pessoa_id"],
            "nome": candidate["nome"],
            "score_vinculo": round(calculate_link_score(rule_hits), 4),
            "tipo_vinculo": self._classify_link(candidate),
            "regras": sorted(set(rule_hits)),
            "fontes_distintas": fontes,
            "contextos_comuns": sorted(candidate["contextos_comuns"]),
            "entidades_relacionadas": sorted(candidate["related_entities"]),
            "evidencias": self._dedupe_evidence(candidate["evidencias"]),
        }

    def _classify_link(self, candidate: dict[str, Any]) -> str:
        contexts = candidate["contextos_comuns"]
        if any(context.startswith("GROUP:") for context in contexts):
            return "criminoso"
        if any(context.startswith("ORG:") for context in contexts):
            return "profissional"
        return "social"

    def _dedupe_evidence(self, evidences: list[dict[str, Any]]) -> list[dict[str, Any]]:
        deduped = {}
        for evidence in evidences:
            key = (evidence.get("chunk_id"), evidence.get("regra"))
            deduped[key] = evidence
        return list(deduped.values())[:MAX_EVIDENCE_PER_CANDIDATE]
