from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from src.auth.dependencies import get_current_user
from src.rag.api.v1.vinculos import get_vinculos, router
from src.rag.services.inference.engine import MAX_CHUNKS_PER_INFERENCE


@pytest.fixture
def vinculos_auth_client() -> Iterator[TestClient]:
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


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
        inquiry_id=1,
        engine=mock_engine,
        user=SimpleNamespace(role="ADMINISTRATOR"),
        db=MagicMock(),
        target_entity_id="person_alvo",
        limit=250,
    )

    assert data["alvo_id"] == "alvo_123"
    assert data["total_vinculos"] == 1
    assert data["vinculos"][0]["pessoa_id"] == "person_1"
    mock_engine.infer_links.assert_called_once_with(
        alvo_id="alvo_123",
        collection_name="inquiry_1_alvo_123",
        target_entity_id="person_alvo",
        target_name=None,
        threshold=0.5,
        limit=250,
    )


def test_get_vinculos_route_rejects_missing_bearer(vinculos_auth_client):
    response = vinculos_auth_client.get("/vinculos/alvo_123?inquiry_id=1")

    assert response.status_code == 401


def test_get_vinculos_route_rejects_disallowed_role(vinculos_auth_client):
    vinculos_auth_client.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role="ANALYST")

    response = vinculos_auth_client.get("/vinculos/alvo_123?inquiry_id=1")

    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient_role"


def test_get_vinculos_limit_query_has_dos_cap():
    route = next(
        route for route in router.routes if isinstance(route, APIRoute) and route.path == "/vinculos/{alvo_id}"
    )
    limit_param = next(param for param in route.dependant.query_params if param.name == "limit")

    assert any(
        getattr(metadata, "le", None) == MAX_CHUNKS_PER_INFERENCE for metadata in limit_param.field_info.metadata
    )
