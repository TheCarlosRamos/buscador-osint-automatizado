import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

from src.rag.api.v1.dossie import get_dossie
from src.rag.api.v1.timeline import get_timeline


class FakeCompiler:
    async def compile(self, **kwargs):
        assert kwargs["include_post_explanations"] is False
        assert kwargs["include_summary"] is False
        assert kwargs["post_explanation_limit"] == 2
        return {
            "alvo": {"alvo_id": kwargs["alvo_id"]},
            "inquiry_id": kwargs["inquiry_id"],
            "collection_name": f"inquiry_{kwargs['inquiry_id']}_{kwargs['alvo_id']}",
            "objetivo_projeto": kwargs["objective"],
            "resumo": {"total_vinculos": 0, "total_eventos_timeline": 0, "total_postagens": 0},
            "vinculos": [],
            "resumo_llm": None,
            "postagens": [],
            "timeline": [],
            "observacoes": [],
        }


class FakeRepository:
    def load_chunks(self, **_kwargs):
        return [{"chunk_id": "chunk-1", "data_criacao": "2026-04-20", "text": "Evento", "metadata": {}}]


class FakeTimelineBuilder:
    def build(self, chunks, *, limit):
        assert chunks[0]["chunk_id"] == "chunk-1"
        assert limit == 20
        return [
            {
                "event_id": "event-1",
                "data": "2026-04-20",
                "fonte": None,
                "source_id": None,
                "source_type": None,
                "url": None,
                "titulo": None,
                "descricao": "Evento",
                "chunk_ids": ["chunk-1"],
                "trechos": ["Evento"],
                "entidades": [],
            }
        ]


def test_get_dossie_delegates_to_compiler_for_admin_user():
    response = asyncio.run(
        get_dossie(
            alvo_id="alvo_1",
            inquiry_id=3,
            compiler=FakeCompiler(),
            user=SimpleNamespace(role="ADMINISTRATOR"),
            db=MagicMock(),
            target_entity_id="person_1",
            target_name=None,
            threshold=0.6,
            limit=50,
            include_explanations=False,
            include_post_explanations=False,
            include_summary=False,
            post_explanation_limit=2,
            objective="Objetivo de teste",
        )
    )

    assert response["collection_name"] == "inquiry_3_alvo_1"
    assert response["objetivo_projeto"] == "Objetivo de teste"


def test_get_timeline_returns_events_for_admin_user():
    response = get_timeline(
        alvo_id="alvo_1",
        inquiry_id=3,
        repository=FakeRepository(),
        timeline_builder=FakeTimelineBuilder(),
        user=SimpleNamespace(role="ADMINISTRATOR"),
        db=MagicMock(),
        chunk_limit=50,
        event_limit=20,
    )

    assert response["collection_name"] == "inquiry_3_alvo_1"
    assert response["total_eventos"] == 1
    assert response["timeline"][0]["chunk_ids"] == ["chunk-1"]
