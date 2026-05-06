from unittest.mock import MagicMock

from fastapi.routing import APIRoute

from src.rag.api.v1.vinculos import get_vinculos, router
from src.rag.services.inference.engine import MAX_CHUNKS_PER_INFERENCE


def test_get_vinculos_returns_inferred_links():
    mock_engine = MagicMock()
    mock_engine.infer_links.return_value = [
        {
            "pessoa_id": "person_1",
            "nome": "Pedro Costa",
            "score_vinculo": 0.6,
            "tipo_vinculo": "profissional",
            "regras": ["co_ocorrencia"],
            "fontes_distintas": ["instagram"],
            "contextos_comuns": ["ORG:empresa_x"],
            "entidades_relacionadas": ["person_alvo"],
            "evidencias": [
                {
                    "chunk_id": "chunk_1",
                    "source_id": "source_1",
                    "fonte": "instagram",
                    "data": "2026-04-20",
                    "regra": "co_ocorrencia",
                    "texto": "Pedro Costa aparece com o alvo.",
                }
            ],
        }
    ]

    data = get_vinculos(
        alvo_id="alvo_123",
        collection_name="inquiry_1",
        engine=mock_engine,
        target_entity_id="person_alvo",
        limit=250,
    )

    assert data["alvo_id"] == "alvo_123"
    assert data["total_vinculos"] == 1
    assert data["vinculos"][0]["pessoa_id"] == "person_1"
    mock_engine.infer_links.assert_called_once_with(
        alvo_id="alvo_123",
        collection_name="inquiry_1",
        target_entity_id="person_alvo",
        target_name=None,
        threshold=0.5,
        limit=250,
    )


def test_get_vinculos_route_requires_investigation_roles():
    route = next(
        route for route in router.routes if isinstance(route, APIRoute) and route.path == "/vinculos/{alvo_id}"
    )
    dependency = route.dependencies[0].dependency
    allowed_roles = dependency.__closure__[0].cell_contents

    assert allowed_roles == frozenset({"INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR"})


def test_get_vinculos_limit_query_has_dos_cap():
    route = next(
        route for route in router.routes if isinstance(route, APIRoute) and route.path == "/vinculos/{alvo_id}"
    )
    limit_param = next(param for param in route.dependant.query_params if param.name == "limit")

    assert any(
        getattr(metadata, "le", None) == MAX_CHUNKS_PER_INFERENCE for metadata in limit_param.field_info.metadata
    )
