import asyncio

import httpx
import pytest

from src.rag.config import settings
from src.rag.services.llm.openrouter import (
    OpenRouterAPIError,
    OpenRouterConfigurationError,
    OpenRouterExplainer,
    OpenRouterInvalidResponseError,
    OpenRouterRequestError,
)


def test_openrouter_prompt_constrains_llm_to_explanation_only():
    explainer = OpenRouterExplainer(api_key="test-key")
    prompt = explainer._build_prompt(
        alvo_id="alvo_1",
        objective="Formar dossie preliminar com timeline e vinculos.",
        link={
            "pessoa_id": "person_2",
            "nome": "Maria Souza",
            "score_vinculo": 0.72,
            "tipo_vinculo": "profissional",
            "regras": ["co_ocorrencia"],
            "fontes_distintas": ["instagram"],
            "contextos_comuns": ["ORG:empresa_x"],
            "evidencias": [
                {
                    "chunk_id": "chunk-1",
                    "fonte": "instagram",
                    "data": "2026-04-20",
                    "regra": "co_ocorrencia",
                    "texto": "Maria aparece com o alvo em uma postagem publica.",
                }
            ],
        },
    )

    assert "Nao decida se o vinculo existe" in prompt
    assert "Use somente as evidencias fornecidas" in prompt
    assert "Formar dossie preliminar" in prompt
    assert "chunk-1" in prompt


def test_openrouter_post_prompt_explains_only_scraped_content():
    explainer = OpenRouterExplainer(api_key="test-key")
    prompt = explainer._build_post_prompt(
        alvo_id="alvo_1",
        objective="Formar dossie preliminar com timeline e vinculos.",
        chunk={
            "chunk_id": "post-1",
            "source_id": "scrap-1",
            "fonte": "instagram",
            "data_criacao": "2026-04-20",
            "text": "Postagem publica menciona Joao Silva em evento na Empresa X.",
            "entities": [{"entity_id": "person_joao", "name": "Joao Silva", "type": "PERSON"}],
            "metadata": {"url": "https://example.test/post/1", "username": "fulano"},
        },
    )

    assert "conteudo de uma postagem coletada por scraper" in prompt
    assert "Nao acrescente fatos externos" in prompt
    assert "usuario @fulano do instagram" in prompt
    assert "informacao retirada do usuario @fulano do instagram" in prompt
    assert "Postagem publica menciona Joao Silva" in prompt
    assert "https://example.test/post/1" in prompt


def test_openrouter_summary_prompt_includes_target_display_name():
    explainer = OpenRouterExplainer(api_key="test-key")
    prompt = explainer._build_summary_prompt(
        alvo_id="search_42",
        target_name="Joao Silva",
        objective="Formar dossie preliminar.",
        chunks=[
            {
                "chunk_id": "chunk-1",
                "fonte": "instagram",
                "data_criacao": "2026-04-20",
                "text": "Joao Silva participou de evento publico.",
            }
        ],
        links=[
            {
                "pessoa_id": "person_2",
                "nome": "Maria Souza",
                "tipo_vinculo": "profissional",
                "score_vinculo": 0.72,
                "regras": ["co_ocorrencia"],
                "fontes_distintas": ["instagram"],
            }
        ],
    )

    assert "Nome do alvo investigado: Joao Silva" in prompt
    assert "Identificador tecnico do alvo: search_42" in prompt
    assert "Nao acrescente fatos externos" in prompt
    assert "Objetivo do projeto" not in prompt
    assert "Nao descreva o sistema" in prompt


def test_openrouter_chat_completion_uses_openai_compatible_endpoint_and_auth():
    captured: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["authorization"] = request.headers.get("Authorization")
        captured["payload"] = request.read()
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Resposta preliminar."}}]},
        )

    explainer = OpenRouterExplainer(
        base_url="https://openrouter.example/api/v1",
        api_key="sk-test",
        model_name="mistralai/mistral-small-2603",
        transport=httpx.MockTransport(handler),
    )

    result = asyncio.run(
        explainer.explain_link(
            alvo_id="alvo_1",
            link={"pessoa_id": "person_1", "evidencias": [{"chunk_id": "chunk-1"}]},
        )
    )

    assert captured["url"] == "https://openrouter.example/api/v1/chat/completions"
    assert captured["authorization"] == "Bearer sk-test"
    assert b'"model":"mistralai/mistral-small-2603"' in captured["payload"]
    assert b'"messages":[{"role":"user","content":"' in captured["payload"]
    assert result["generated_by"] == "openrouter"
    assert result["model"] == "mistralai/mistral-small-2603"
    assert result["text"] == "Resposta preliminar."


def test_openrouter_requires_api_key():
    explainer = OpenRouterExplainer(api_key="")

    with pytest.raises(OpenRouterConfigurationError, match="OPENROUTER_API_KEY"):
        asyncio.run(explainer._chat_completion(prompt="teste", max_tokens=16))


def test_openrouter_http_error_is_clear():
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "No auth credentials found"}})

    explainer = OpenRouterExplainer(api_key="bad-key", transport=httpx.MockTransport(handler))

    with pytest.raises(OpenRouterAPIError, match="HTTP 401"):
        asyncio.run(explainer._chat_completion(prompt="teste", max_tokens=16))


def test_openrouter_timeout_is_clear():
    async def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout")

    explainer = OpenRouterExplainer(api_key="test-key", transport=httpx.MockTransport(handler))

    with pytest.raises(OpenRouterRequestError, match="timed out"):
        asyncio.run(explainer._chat_completion(prompt="teste", max_tokens=16))


def test_openrouter_invalid_response_is_clear():
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": ""}}]})

    explainer = OpenRouterExplainer(api_key="test-key", transport=httpx.MockTransport(handler))

    with pytest.raises(OpenRouterInvalidResponseError, match="empty message"):
        asyncio.run(explainer._chat_completion(prompt="teste", max_tokens=16))


def test_openrouter_explainer_uses_separate_summary_timeout():
    explainer = OpenRouterExplainer(
        api_key="test-key",
        timeout_seconds=3,
        summary_timeout_seconds=120,
    )

    assert explainer.timeout_seconds == 3
    assert explainer.summary_timeout_seconds == 120
    assert settings.OPENROUTER_MODEL == "mistralai/mistral-small-2603"
