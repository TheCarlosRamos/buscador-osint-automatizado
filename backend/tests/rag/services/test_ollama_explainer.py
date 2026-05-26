from src.rag.config import settings
from src.rag.services.llm.ollama import OllamaExplainer


def test_ollama_prompt_constrains_llm_to_explanation_only():
    explainer = OllamaExplainer(base_url="http://localhost:11434", model_name="llama3.1:8b")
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


def test_ollama_post_prompt_explains_only_scraped_content():
    explainer = OllamaExplainer(base_url="http://localhost:11434", model_name="llama3.1:8b")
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


def test_ollama_summary_prompt_includes_target_display_name():
    explainer = OllamaExplainer(base_url="http://localhost:11434", model_name="llama3.1:8b")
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


def test_ollama_explainer_uses_separate_summary_timeout():
    explainer = OllamaExplainer(
        base_url="http://localhost:11434",
        model_name="llama3.1:8b",
        timeout_seconds=3,
        summary_timeout_seconds=120,
    )

    assert explainer.timeout_seconds == 3
    assert explainer.summary_timeout_seconds == 120
    assert settings.OLLAMA_KEEP_ALIVE
