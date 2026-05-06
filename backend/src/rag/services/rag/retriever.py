from typing import Any

from qdrant_client.http import models

from src.rag.db.qdrant_client import get_qdrant_client


class QdrantEntityRetriever:
    """Retrieves semantically related chunks for extracted entities."""

    def __init__(self, embedder: Any, client: Any | None = None) -> None:
        self.embedder = embedder
        self.client = client or get_qdrant_client()

    def search_by_entity(
        self,
        *,
        entity_text: str,
        collection_name: str,
        limit: int = 5,
        context_window: int = 1,
        alvo_id: str | None = None,
        fonte: str | None = None,
        data_criacao: str | None = None,
    ) -> list[dict[str, Any]]:
        query_vector = self.embedder.model.encode(entity_text).tolist()
        query_filter = self._build_filter(alvo_id=alvo_id, fonte=fonte, data_criacao=data_criacao)

        response = self.client.query_points(
            collection_name=collection_name,
            query=query_vector,
            limit=limit,
            query_filter=query_filter,
            with_payload=True,
        )

        results = []
        for point in response.points:
            payload = dict(point.payload or {})
            neighbors = self._fetch_neighbors(
                collection_name=collection_name,
                scrap_id=payload.get("scrap_id"),
                chunk_index=payload.get("chunk_index"),
                context_window=context_window,
                alvo_id=alvo_id,
                fonte=fonte,
                data_criacao=data_criacao,
            )
            results.append(
                {
                    "chunk_id": str(point.id),
                    "score": point.score,
                    "text": payload.get("text"),
                    "metadata": payload,
                    "contexto": neighbors,
                }
            )

        return results

    def _fetch_neighbors(
        self,
        *,
        collection_name: str,
        scrap_id: str | None,
        chunk_index: int | None,
        context_window: int,
        alvo_id: str | None,
        fonte: str | None,
        data_criacao: str | None,
    ) -> list[dict[str, Any]]:
        if scrap_id is None or chunk_index is None:
            return []

        filter_conditions = [
            models.FieldCondition(key="scrap_id", match=models.MatchValue(value=scrap_id)),
            models.FieldCondition(
                key="chunk_index",
                range=models.Range(gte=chunk_index - context_window, lte=chunk_index + context_window),
            ),
        ]

        optional_filter = self._build_filter(alvo_id=alvo_id, fonte=fonte, data_criacao=data_criacao)
        if optional_filter:
            filter_conditions.extend(optional_filter.must or [])

        points, _ = self.client.scroll(
            collection_name=collection_name,
            scroll_filter=models.Filter(must=filter_conditions),
            with_payload=True,
            limit=(context_window * 2) + 1,
        )

        serialized = [
            {
                "chunk_id": str(point.id),
                "text": point.payload.get("text"),
                "chunk_index": point.payload.get("chunk_index"),
                "metadata": dict(point.payload or {}),
            }
            for point in points
        ]
        serialized.sort(key=lambda item: item.get("chunk_index") or 0)
        return serialized

    def _build_filter(
        self,
        *,
        alvo_id: str | None,
        fonte: str | None,
        data_criacao: str | None,
    ) -> models.Filter | None:
        must_conditions = []

        if alvo_id:
            must_conditions.append(models.FieldCondition(key="alvo_id", match=models.MatchValue(value=alvo_id)))
        if fonte:
            must_conditions.append(models.FieldCondition(key="fonte", match=models.MatchValue(value=fonte)))
        if data_criacao:
            must_conditions.append(
                models.FieldCondition(key="data_criacao", match=models.MatchValue(value=data_criacao))
            )

        if not must_conditions:
            return None

        return models.Filter(must=must_conditions)
