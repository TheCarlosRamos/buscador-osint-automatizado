from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database.connection import Base
from database.models import Inquiry, Search, User
from src.auth import security
from src.auth.dependencies import get_auth_settings, get_db, get_jwt_secret, get_wazuh_emitter
from src.core.config import AuthSettings, SIEMSettings
from src.main import create_app
from src.observability.wazuh import WazuhEmitter
from src.rag.config import settings
from src.rag.services.ingestion.chunker import SemanticChunker
from src.rag.services.ingestion.qdrant_indexer import QdrantIndexer

pytestmark = pytest.mark.integration

VECTOR_SIZE = 4


class _NoopEmitter(WazuhEmitter):
    def __init__(self) -> None:
        super().__init__(SIEMSettings(transport="noop"))


@pytest.fixture
def app_with_real_auth() -> Iterator[tuple[TestClient, sessionmaker]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, future=True)

    def _override_get_db() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    auth_settings = AuthSettings(
        jwt_secret_key="rag-e2e-integration-secret",
        access_token_ttl_minutes=15,
        refresh_token_ttl_hours=8,
        failed_login_threshold=5,
        lockout_minutes=15,
    )

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_auth_settings] = lambda: auth_settings
    app.dependency_overrides[get_jwt_secret] = lambda: auth_settings.jwt_secret_key
    app.dependency_overrides[get_wazuh_emitter] = lambda: _NoopEmitter()

    client = TestClient(app)
    try:
        yield client, session_factory
    finally:
        client.close()
        app.dependency_overrides.clear()
        engine.dispose()


@pytest.fixture
def real_qdrant_client() -> Iterator[QdrantClient]:
    client = QdrantClient(host=settings.QDRANT_HOST, port=settings.QDRANT_PORT, check_compatibility=False)
    try:
        client.get_collections()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(
            "Qdrant real indisponivel; suba com: "
            "cd backend && docker compose -f rag_services/docker-compose.yml up -d qdrant "
            f"({exc.__class__.__name__})"
        )
    yield client
    client.close()


@pytest.fixture
def ollama_ready() -> str:
    base_url = settings.OLLAMA_BASE_URL.rstrip("/")
    model_name = os.getenv("RAG_INTEGRATION_LLM_MODEL", settings.LLM_MODEL_NAME)
    try:
        response = httpx.get(f"{base_url}/api/tags", timeout=5)
        response.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(
            "Ollama real indisponivel; suba com: "
            "cd backend && docker compose -f rag_services/docker-compose.yml up -d ollama "
            f"({exc.__class__.__name__})"
        )

    models_available = {model.get("name") for model in response.json().get("models", [])}
    resolved_model = model_name if ":" in model_name else f"{model_name}:latest"
    if model_name in models_available:
        return model_name
    if resolved_model in models_available:
        return resolved_model
    pytest.skip(f"Modelo Ollama {model_name!r} nao carregado. Modelos disponiveis: {sorted(models_available)}")


def test_dossie_endpoint_runs_full_rag_flow_with_real_qdrant_ollama_and_auth(
    app_with_real_auth: tuple[TestClient, sessionmaker],
    real_qdrant_client: QdrantClient,
    ollama_ready: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, session_factory = app_with_real_auth
    monkeypatch.setattr(settings, "LLM_MODEL_NAME", ollama_ready)
    monkeypatch.setattr(settings, "LLM_TIMEOUT_SECONDS", 120.0)
    monkeypatch.setattr(settings, "LLM_NUM_PREDICT", 96)
    monkeypatch.setattr(settings, "LLM_POST_EXPLANATION_LIMIT", 1)

    run_id = uuid.uuid4().hex[:8]
    alvo_id = f"alvo_e2e_{run_id}"
    collection_name = f"inquiry_1_{alvo_id}"
    email = f"rag-e2e-{run_id}@pcdf.example.com"
    password = "strong-pass-1"

    _seed_inquiry_search_and_user(session_factory, email=email, password=password)
    access_token = _login(client, email=email, password=password)
    _ingest_osint_chunks_into_qdrant(
        client=real_qdrant_client,
        collection_name=collection_name,
        alvo_id=alvo_id,
        inquiry_id="1",
    )

    try:
        response = client.get(
            f"/api/v1/dossie/{alvo_id}",
            params={
                "inquiry_id": 1,
                "target_entity_id": "person_joao",
                "threshold": 0.1,
                "post_explanation_limit": 1,
            },
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=90,
        )

        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["collection_name"] == collection_name
        assert payload["resumo"]["total_chunks"] >= 2
        assert payload["resumo"]["total_vinculos"] >= 1
        assert payload["resumo"]["total_eventos_timeline"] >= 2
        assert payload["resumo"]["total_postagens"] >= 2
        assert payload["resumo"]["total_postagens_com_explicacao_llm"] == 1

        first_link = payload["vinculos"][0]
        assert first_link["pessoa_id"] == "person_maria"
        assert first_link["explicacao_llm"]["status"] == "ok"
        assert first_link["explicacao_llm"]["generated_by"] == "ollama"
        assert first_link["explicacao_llm"]["model"] == ollama_ready
        assert first_link["explicacao_llm"]["is_ai_generated"] is True
        assert first_link["explicacao_llm"]["text"]
        explanation_chunk_ids = set(first_link["explicacao_llm"]["source_chunk_ids"])
        assert explanation_chunk_ids & {"scrap_rede_chunk_000", "scrap_diario_chunk_000"}

        timeline_dates = [event["data"] for event in payload["timeline"]]
        assert timeline_dates == sorted(timeline_dates)
        assert {"instagram", "diario_oficial"}.issubset({event["fonte"] for event in payload["timeline"]})

        explained_posts = [post for post in payload["postagens"] if post.get("explicacao_llm")]
        assert len(explained_posts) == 1
        assert explained_posts[0]["explicacao_llm"]["status"] == "ok"
        assert explained_posts[0]["explicacao_llm"]["generated_by"] == "ollama"
        assert explained_posts[0]["explicacao_llm"]["is_ai_generated"] is True
        assert explained_posts[0]["explicacao_llm"]["source_chunk_ids"] == [explained_posts[0]["chunk_id"]]
        assert explained_posts[0]["usuario_rede_social"] == "@fulano"
        assert explained_posts[0]["source_attribution"]["descricao"] == "usuario @fulano do instagram"
        assert explained_posts[0]["explicacao_llm"]["source_attribution"]["usuario"] == "@fulano"
        assert explained_posts[0]["explicacao_llm"]["source_attribution"]["fonte"] == "instagram"

        resumo_llm = payload.get("resumo_llm") or {}
        assert resumo_llm.get("status") == "ok", resumo_llm
        assert resumo_llm.get("generated_by") == "ollama"
        assert resumo_llm.get("is_ai_generated") is True
        assert resumo_llm.get("text")
        assert resumo_llm.get("model") == ollama_ready
    finally:
        real_qdrant_client.delete_collection(collection_name=collection_name)


def _seed_inquiry_search_and_user(session_factory: sessionmaker, *, email: str, password: str) -> None:
    session = session_factory()
    try:
        user = User(
            name="Investigador RAG E2E",
            email=email,
            password_hash=security.hash_password(password),
            role="INVESTIGATOR",
            status="active",
        )
        session.add(user)
        session.flush()
        inquiry = Inquiry(id=1, code=f"RAG-E2E-{uuid.uuid4().hex[:8]}", status="open")
        session.add(inquiry)
        session.flush()
        session.add(Search(id=1, inquiry_id=inquiry.id, query="Joao Silva", status="completed", created_by=user.id))
        session.commit()
    finally:
        session.close()


def _login(client: TestClient, *, email: str, password: str) -> str:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _ingest_osint_chunks_into_qdrant(
    *,
    client: QdrantClient,
    collection_name: str,
    alvo_id: str,
    inquiry_id: str,
) -> None:
    scraps = [
        {
            "id": "scrap_rede",
            "fonte": "instagram",
            "username": "fulano",
            "url": "https://instagram.example/@fulano/p/1",
            "data": "2026-04-20",
            "text": "Joao Silva aparece em postagem publica ao lado de Maria Souza na sede da Empresa X.",
        },
        {
            "id": "scrap_diario",
            "fonte": "diario_oficial",
            "data": "2026-04-22",
            "text": "Diario Oficial cita Maria Souza e Joao Silva em ato relacionado a Empresa X.",
        },
    ]

    chunker = SemanticChunker(chunk_size=500, chunk_overlap=0)
    chunks = chunker.chunk_all(scraps, alvo_id)
    entity_map = {
        "scrap_rede_chunk_000": [
            {"entity_id": "person_joao", "name": "Joao Silva", "type": "PERSON"},
            {"entity_id": "person_maria", "name": "Maria Souza", "type": "PERSON"},
            {"entity_id": "empresa_x", "name": "Empresa X", "type": "ORG"},
        ],
        "scrap_diario_chunk_000": [
            {"entity_id": "person_joao", "name": "Joao Silva", "type": "PERSON"},
            {"entity_id": "person_maria", "name": "Maria Souza", "type": "PERSON"},
            {"entity_id": "empresa_x", "name": "Empresa X", "type": "ORG"},
        ],
    }

    for index, chunk in enumerate(chunks):
        chunk["entities"] = entity_map[chunk["chunk_id"]]
        chunk["embedding"] = _deterministic_vector(index)

    indexer = QdrantIndexer()
    indexer.client = client
    indexer.index_chunks(chunks, collection_name, inquiry_id, VECTOR_SIZE)

    collection = client.get_collection(collection_name=collection_name)
    assert collection.points_count == len(chunks)


def _deterministic_vector(index: int) -> list[float]:
    vectors = [
        [1.0, 0.0, 0.0, 0.0],
        [0.9, 0.1, 0.0, 0.0],
    ]
    return vectors[index % len(vectors)]
