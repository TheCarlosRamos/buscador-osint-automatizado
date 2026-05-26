import asyncio
from types import SimpleNamespace

from src.rag.services.dossie.compiler import DossieCompiler, QdrantDossieRepository, TimelineBuilder


class FakeQdrantClient:
    def __init__(self, payloads):
        self.payloads = payloads

    def scroll(self, **_kwargs):
        points = [SimpleNamespace(id=f"point-{index}", payload=payload) for index, payload in enumerate(self.payloads)]
        return points, None


class FakeEngine:
    def infer_links(self, **_kwargs):
        return [
            {
                "pessoa_id": "person_2",
                "nome": "Maria Souza",
                "score_vinculo": 0.72,
                "tipo_vinculo": "profissional",
                "regras": ["co_ocorrencia", "contexto_comum"],
                "fontes_distintas": ["diario_oficial"],
                "contextos_comuns": ["ORG:empresa_x"],
                "entidades_relacionadas": ["person_1"],
                "evidencias": [
                    {
                        "chunk_id": "chunk-1",
                        "source_id": "scrap-1",
                        "fonte": "diario_oficial",
                        "data": "2026-04-20",
                        "regra": "co_ocorrencia",
                        "texto": "Maria aparece no mesmo contexto do alvo.",
                    }
                ],
            }
        ]


class FakeExplainer:
    model_name = "llama3.1:8b"

    async def explain_link(self, **_kwargs):
        return {
            "status": "ok",
            "generated_by": "ollama",
            "model": self.model_name,
            "prompt_version": "test",
            "is_ai_generated": True,
            "text": "Explicacao preliminar baseada nas evidencias.",
            "source_chunk_ids": ["chunk-1"],
        }

    async def explain_post(self, **kwargs):
        source_attribution = kwargs["chunk"]["source_attribution"]
        return {
            "status": "ok",
            "generated_by": "ollama",
            "model": self.model_name,
            "prompt_version": "test-post",
            "is_ai_generated": True,
            "text": f"Postagem explicada a partir de {source_attribution['descricao']}.",
            "source_chunk_ids": [kwargs["chunk"]["chunk_id"]],
            "source_attribution": source_attribution,
        }

    async def summarize_dossier(self, **_kwargs):
        return {
            "status": "ok",
            "generated_by": "ollama",
            "model": self.model_name,
            "prompt_version": "test-summary",
            "is_ai_generated": True,
            "text": "Resumo executivo gerado pelo LLM local.",
            "source_chunk_ids": ["chunk-1"],
        }


class FailingExplainer(FakeExplainer):
    async def explain_link(self, **_kwargs):
        raise RuntimeError("ollama offline")

    async def explain_post(self, **_kwargs):
        raise RuntimeError("ollama offline")

    async def summarize_dossier(self, **_kwargs):
        raise RuntimeError("ollama offline")


def test_repository_normalizes_qdrant_payloads():
    repository = QdrantDossieRepository(
        client=FakeQdrantClient(
            [
                {
                    "chunk_id": "chunk-1",
                    "source_id": "scrap-1",
                    "text": "Texto coletado",
                    "entities": [{"entity_id": "person_1", "name": "Joao Silva", "type": "PERSON"}],
                    "metadata": {"fonte": "instagram", "date": "2026-04-21", "url": "https://example.test"},
                    "alvo_id": "alvo_1",
                }
            ]
        )
    )

    chunks = repository.load_chunks(alvo_id="alvo_1", collection_name="inquiry_1_alvo_1")

    assert chunks[0]["chunk_id"] == "chunk-1"
    assert chunks[0]["fonte"] == "instagram"
    assert chunks[0]["data_criacao"] == "2026-04-21"
    assert chunks[0]["entities"][0]["name"] == "Joao Silva"


def test_timeline_builder_sorts_mixed_timezone_dates():
    builder = TimelineBuilder()
    chunks = [
        {
            "chunk_id": "chunk-aware",
            "source_id": "scrap-1",
            "fonte": "instagram",
            "data_criacao": "2026-04-21T10:00:00+00:00",
            "text": "Evento com timezone",
            "entities": [],
            "metadata": {},
        },
        {
            "chunk_id": "chunk-naive",
            "source_id": "scrap-2",
            "fonte": "diario_oficial",
            "data_criacao": "2026-04-20T08:00:00",
            "text": "Evento sem timezone",
            "entities": [],
            "metadata": {},
        },
    ]

    timeline = builder.build(chunks)

    assert [event["data"] for event in timeline] == ["2026-04-20T08:00:00", "2026-04-21T10:00:00+00:00"]


def test_timeline_builder_sorts_events_and_keeps_chain_of_custody_fields():
    builder = TimelineBuilder()
    chunks = [
        {
            "chunk_id": "chunk-2",
            "source_id": "scrap-2",
            "fonte": "jusbrasil",
            "data_criacao": "2026-04-22",
            "text": "Evento posterior",
            "entities": [],
            "metadata": {"url": "https://example.test/2"},
        },
        {
            "chunk_id": "chunk-1",
            "source_id": "scrap-1",
            "fonte": "diario_oficial",
            "data_criacao": "2026-04-20",
            "text": "Evento anterior",
            "entities": [{"entity_id": "person_1", "name": "Joao Silva", "type": "PERSON"}],
            "metadata": {"title": "Nomeacao"},
        },
    ]

    timeline = builder.build(chunks)

    assert [event["data"] for event in timeline] == ["2026-04-20", "2026-04-22"]
    assert timeline[0]["chunk_ids"] == ["chunk-1"]
    assert timeline[0]["titulo"] == "Nomeacao"
    assert timeline[0]["entidades"][0]["entity_id"] == "person_1"


def test_dossie_compiler_adds_local_llm_explanations():
    payloads = [
        {
            "chunk_id": "chunk-1",
            "source_id": "scrap-1",
            "text": "Joao Silva e Maria Souza aparecem na Empresa X.",
            "entities": [
                {"entity_id": "person_1", "name": "Joao Silva", "type": "PERSON"},
                {"entity_id": "person_2", "name": "Maria Souza", "type": "PERSON"},
                {"entity_id": "empresa_x", "name": "Empresa X", "type": "ORG"},
            ],
            "metadata": {
                "fonte": "instagram",
                "date": "2026-04-20",
                "username": "fulano",
                "url": "https://instagram.example/@fulano/post/1",
            },
        }
    ]
    compiler = DossieCompiler(
        repository=QdrantDossieRepository(client=FakeQdrantClient(payloads)),
        engine=FakeEngine(),
        explainer=FakeExplainer(),
    )

    dossie = asyncio.run(
        compiler.compile(
            alvo_id="alvo_1",
            inquiry_id=7,
            target_entity_id="person_1",
            include_explanations=True,
        )
    )

    assert dossie["collection_name"] == "inquiry_7_alvo_1"
    assert dossie["resumo"]["total_vinculos"] == 1
    assert dossie["resumo"]["total_postagens"] == 1
    assert dossie["resumo_llm"]["status"] == "ok"
    assert dossie["resumo_llm"]["text"] == "Resumo executivo gerado pelo LLM local."
    assert dossie["vinculos"][0]["explicacao_llm"]["status"] == "ok"
    assert dossie["postagens"][0]["chunk_id"] == "chunk-1"
    assert dossie["postagens"][0]["fonte"] == "instagram"
    assert dossie["postagens"][0]["usuario_rede_social"] == "@fulano"
    assert dossie["postagens"][0]["source_attribution"]["descricao"] == "usuario @fulano do instagram"
    assert dossie["postagens"][0]["explicacao_llm"]["status"] == "ok"
    assert dossie["postagens"][0]["explicacao_llm"]["source_chunk_ids"] == ["chunk-1"]
    assert dossie["postagens"][0]["explicacao_llm"]["source_attribution"]["usuario"] == "@fulano"
    assert dossie["timeline"][0]["fonte"] == "instagram"


class EmptyEngine:
    def infer_links(self, **_kwargs):
        return []


def test_dossie_compiler_skips_llm_summary_when_no_rag_content():
    compiler = DossieCompiler(
        repository=QdrantDossieRepository(client=FakeQdrantClient([])),
        engine=EmptyEngine(),
        explainer=FakeExplainer(),
    )

    dossie = asyncio.run(compiler.compile(alvo_id="alvo_1", inquiry_id=7, include_explanations=False))

    assert dossie["resumo_llm"]["status"] == "skipped"
    assert dossie["resumo_llm"]["is_ai_generated"] is False


def test_dossie_compiler_keeps_dossier_available_when_ollama_fails():
    compiler = DossieCompiler(
        repository=QdrantDossieRepository(client=FakeQdrantClient([])),
        engine=FakeEngine(),
        explainer=FailingExplainer(),
    )

    dossie = asyncio.run(compiler.compile(alvo_id="alvo_1", inquiry_id=7, include_explanations=True))

    explanation = dossie["vinculos"][0]["explicacao_llm"]
    assert explanation["status"] == "unavailable"
    assert explanation["source_chunk_ids"] == ["chunk-1"]
    assert dossie["resumo_llm"]["status"] == "unavailable"
    assert dossie["resumo_llm"]["is_ai_generated"] is False
    assert dossie["resumo_llm"]["error"] == "RuntimeError"


def test_dossie_compiler_keeps_scraped_posts_when_post_llm_fails():
    payloads = [
        {
            "chunk_id": "chunk-1",
            "source_id": "scrap-1",
            "text": "Postagem publica coletada pelo scraper.",
            "entities": [],
            "metadata": {"fonte": "instagram", "date": "2026-04-20", "handle": "@beltrano"},
        }
    ]
    compiler = DossieCompiler(
        repository=QdrantDossieRepository(client=FakeQdrantClient(payloads)),
        engine=FakeEngine(),
        explainer=FailingExplainer(),
    )

    dossie = asyncio.run(
        compiler.compile(
            alvo_id="alvo_1",
            inquiry_id=7,
            include_explanations=False,
            include_post_explanations=True,
        )
    )

    assert dossie["postagens"][0]["texto"] == "Postagem publica coletada pelo scraper."
    assert dossie["postagens"][0]["source_attribution"]["descricao"] == "usuario @beltrano do instagram"
    assert dossie["postagens"][0]["explicacao_llm"]["status"] == "unavailable"
    assert dossie["postagens"][0]["explicacao_llm"]["source_chunk_ids"] == ["chunk-1"]
    assert dossie["postagens"][0]["explicacao_llm"]["source_attribution"]["usuario"] == "@beltrano"
