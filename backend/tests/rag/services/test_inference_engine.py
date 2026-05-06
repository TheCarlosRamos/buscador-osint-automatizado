from qdrant_client import QdrantClient
from qdrant_client.http import models

from src.rag.services.inference import LinkInferenceEngine


def person(entity_id: str, name: str) -> dict:
    return {"entity_id": entity_id, "name": name, "type": "PERSON"}


def org(entity_id: str, name: str) -> dict:
    return {"entity_id": entity_id, "name": name, "type": "ORG"}


def seed_collection(client: QdrantClient, collection_name: str) -> None:
    client.create_collection(
        collection_name=collection_name,
        vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE),
    )
    client.upsert(
        collection_name=collection_name,
        points=[
            models.PointStruct(
                id=1,
                vector=[0.1, 0.2, 0.3],
                payload={
                    "chunk_id": "scrap_1_chunk_000",
                    "source_id": "scrap_1",
                    "text": "João Silva aparece com Pedro Costa em reunião na Empresa X.",
                    "entities": [
                        person("person_joao", "João Silva"),
                        person("person_pedro", "Pedro Costa"),
                        org("org_empresa_x", "Empresa X"),
                    ],
                    "fonte": "instagram",
                    "data_criacao": "2026-04-20",
                    "alvo_id": "alvo_123",
                },
            ),
            models.PointStruct(
                id=2,
                vector=[0.2, 0.3, 0.4],
                payload={
                    "chunk_id": "scrap_2_chunk_000",
                    "source_id": "scrap_2",
                    "text": "Pedro Costa foi citado novamente em contrato da Empresa X.",
                    "entities": [person("person_pedro", "Pedro Costa"), org("org_empresa_x", "Empresa X")],
                    "fonte": "jusbrasil",
                    "data_criacao": "2026-04-21",
                    "alvo_id": "alvo_123",
                },
            ),
            models.PointStruct(
                id=3,
                vector=[0.3, 0.4, 0.5],
                payload={
                    "chunk_id": "scrap_3_chunk_000",
                    "source_id": "scrap_3",
                    "text": "Registro de outro alvo.",
                    "entities": [person("person_outro", "Outro Alvo")],
                    "fonte": "diario_oficial",
                    "alvo_id": "alvo_999",
                },
            ),
        ],
    )


def test_infer_links_scores_cooccurrence_and_common_context():
    client = QdrantClient(":memory:")
    collection_name = "inference_links"
    seed_collection(client, collection_name)

    engine = LinkInferenceEngine(client=client)
    links = engine.infer_links(
        alvo_id="alvo_123",
        collection_name=collection_name,
        target_entity_id="person_joao",
    )

    assert len(links) == 1
    link = links[0]
    assert link["pessoa_id"] == "person_pedro"
    assert link["score_vinculo"] == 0.75
    assert link["tipo_vinculo"] == "profissional"
    assert link["regras"] == ["co_ocorrencia", "contexto_comum", "mesma_data", "mesma_fonte"]
    assert link["fontes_distintas"] == ["instagram", "jusbrasil"]
    assert len(link["evidencias"]) >= 2


def test_infer_links_filters_by_alvo_id_and_threshold():
    client = QdrantClient(":memory:")
    collection_name = "inference_threshold"
    seed_collection(client, collection_name)

    engine = LinkInferenceEngine(client=client)
    links = engine.infer_links(
        alvo_id="alvo_123",
        collection_name=collection_name,
        target_entity_id="person_joao",
        threshold=0.8,
    )

    assert links == []


def test_infer_links_does_not_inflate_score_with_repeated_rule_hits():
    client = QdrantClient(":memory:")
    collection_name = "inference_repeated_rules"
    seed_collection(client, collection_name)
    client.upsert(
        collection_name=collection_name,
        points=[
            models.PointStruct(
                id=4,
                vector=[0.4, 0.5, 0.6],
                payload={
                    "chunk_id": "scrap_4_chunk_000",
                    "source_id": "scrap_4",
                    "text": "João Silva aparece novamente com Pedro Costa.",
                    "entities": [person("person_joao", "João Silva"), person("person_pedro", "Pedro Costa")],
                    "fonte": "instagram",
                    "data_criacao": "2026-04-22",
                    "alvo_id": "alvo_123",
                },
            )
        ],
    )

    engine = LinkInferenceEngine(client=client)
    links = engine.infer_links(
        alvo_id="alvo_123",
        collection_name=collection_name,
        target_entity_id="person_joao",
    )

    assert links[0]["score_vinculo"] == 0.75


def test_infer_links_caps_scroll_limit():
    class FakeClient:
        def __init__(self) -> None:
            self.scroll_limit = None

        def scroll(self, **kwargs):
            self.scroll_limit = kwargs["limit"]
            return [], None

    client = FakeClient()
    engine = LinkInferenceEngine(client=client)

    links = engine.infer_links(
        alvo_id="alvo_123",
        collection_name="inference_limit",
        limit=999999999,
    )

    assert links == []
    assert client.scroll_limit == 5000
