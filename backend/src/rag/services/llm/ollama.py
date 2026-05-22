from __future__ import annotations

from typing import Any

import httpx
import structlog

from src.rag.config import settings
from src.rag.services.utils import source_attribution

logger = structlog.get_logger(__name__)
PROMPT_VERSION = "rag-link-explainer-v1"
POST_PROMPT_VERSION = "rag-post-explainer-v1"
SUMMARY_PROMPT_VERSION = "rag-dossier-summary-v1"
MAX_EVIDENCES_PER_PROMPT = 5
MAX_EVIDENCE_TEXT_CHARS = 700
MAX_SUMMARY_CHUNKS = 5
MAX_SUMMARY_LINKS = 4
MAX_SUMMARY_TEXT_CHARS = 360
# Upper cap when env LLM_SUMMARY_NUM_PREDICT is misconfigured very high.
_MAX_SUMMARY_NUM_PREDICT_CAP = 384
MAX_POST_TEXT_CHARS = 1800

DEFAULT_PROJECT_OBJECTIVE = (
    "Apoiar a fase de Inteligencia Policial reduzindo o tempo de levantamento em fontes abertas, "
    "compilando vinculos, antecedentes, presenca em redes sociais e cronologia para um dossie preliminar "
    "que subsidia decisoes investigativas dentro do escopo legal."
)


class OllamaExplainer:
    """Generates natural-language explanations for deterministic RAG link findings."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        model_name: str | None = None,
        timeout_seconds: float | None = None,
        summary_timeout_seconds: float | None = None,
    ) -> None:
        self.base_url = (base_url or settings.OLLAMA_BASE_URL).rstrip("/")
        self.model_name = model_name or settings.LLM_MODEL_NAME
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else settings.LLM_TIMEOUT_SECONDS
        self.summary_timeout_seconds = (
            summary_timeout_seconds
            if summary_timeout_seconds is not None
            else settings.LLM_SUMMARY_TIMEOUT_SECONDS
        )

    async def explain_link(
        self,
        *,
        alvo_id: str,
        link: dict[str, Any],
        objective: str = DEFAULT_PROJECT_OBJECTIVE,
    ) -> dict[str, Any]:
        source_chunk_ids = [
            evidence.get("chunk_id") for evidence in link.get("evidencias", []) if evidence.get("chunk_id")
        ]
        prompt = self._build_prompt(alvo_id=alvo_id, link=link, objective=objective)

        logger.info("llm_explanation_requested", alvo_id=alvo_id, pessoa_id=link.get("pessoa_id"))
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(
                f"{self.base_url}/api/generate",
                json={
                    "model": self.model_name,
                    "prompt": prompt,
                    "stream": False,
                    "options": {"temperature": 0.1, "num_predict": settings.LLM_NUM_PREDICT},
                },
            )
            response.raise_for_status()

        text = (response.json().get("response") or "").strip()
        if not text:
            raise ValueError("empty Ollama response")

        return {
            "status": "ok",
            "generated_by": "ollama",
            "model": self.model_name,
            "prompt_version": PROMPT_VERSION,
            "is_ai_generated": True,
            "text": text,
            "source_chunk_ids": source_chunk_ids,
        }

    async def explain_post(
        self,
        *,
        alvo_id: str,
        chunk: dict[str, Any],
        objective: str = DEFAULT_PROJECT_OBJECTIVE,
    ) -> dict[str, Any]:
        chunk_id = chunk.get("chunk_id")
        prompt = self._build_post_prompt(alvo_id=alvo_id, chunk=chunk, objective=objective)

        logger.info("llm_post_explanation_requested", alvo_id=alvo_id, chunk_id=chunk_id)
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(
                f"{self.base_url}/api/generate",
                json={
                    "model": self.model_name,
                    "prompt": prompt,
                    "stream": False,
                    "options": {"temperature": 0.1, "num_predict": settings.LLM_NUM_PREDICT},
                },
            )
            response.raise_for_status()

        text = (response.json().get("response") or "").strip()
        if not text:
            raise ValueError("empty Ollama response")

        chunk_attribution = source_attribution(chunk)
        return {
            "status": "ok",
            "generated_by": "ollama",
            "model": self.model_name,
            "prompt_version": POST_PROMPT_VERSION,
            "is_ai_generated": True,
            "text": text,
            "source_chunk_ids": [str(chunk_id)] if chunk_id else [],
            "source_attribution": chunk_attribution,
        }

    async def summarize_dossier(
        self,
        *,
        alvo_id: str,
        chunks: list[dict[str, Any]],
        links: list[dict[str, Any]],
        objective: str = DEFAULT_PROJECT_OBJECTIVE,
        target_name: str | None = None,
    ) -> dict[str, Any]:
        source_chunk_ids = [str(chunk["chunk_id"]) for chunk in chunks[:MAX_SUMMARY_CHUNKS] if chunk.get("chunk_id")]
        prompt = self._build_summary_prompt(
            alvo_id=alvo_id,
            chunks=chunks,
            links=links,
            objective=objective,
            target_name=target_name,
        )

        timeout = httpx.Timeout(
            connect=30.0,
            read=self.summary_timeout_seconds,
            write=30.0,
            pool=30.0,
        )
        logger.info(
            "llm_dossier_summary_requested",
            alvo_id=alvo_id,
            target_name=target_name,
            total_chunks=len(chunks),
            total_links=len(links),
            summary_timeout_seconds=self.summary_timeout_seconds,
        )
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/generate",
                json={
                    "model": self.model_name,
                    "prompt": prompt,
                    "stream": False,
                    "keep_alive": settings.OLLAMA_KEEP_ALIVE,
                    "options": {
                        "temperature": 0.1,
                        "num_predict": min(
                            settings.LLM_NUM_PREDICT,
                            settings.LLM_SUMMARY_NUM_PREDICT,
                            _MAX_SUMMARY_NUM_PREDICT_CAP,
                        ),
                        "num_thread": 4,
                    },
                },
            )
            response.raise_for_status()

        raw = (response.json().get("response") or "").strip()
        if not raw:
            raise ValueError("empty Ollama response")

        from src.dossier.llm_plain_text import plain_text_from_llm_output  # noqa: PLC0415

        text = plain_text_from_llm_output(raw)
        if not text:
            raise ValueError("empty Ollama response after plain-text normalization")

        return {
            "status": "ok",
            "generated_by": "ollama",
            "model": self.model_name,
            "prompt_version": SUMMARY_PROMPT_VERSION,
            "is_ai_generated": True,
            "format": "plain",
            "text": text,
            "source_chunk_ids": source_chunk_ids,
        }

    def _build_prompt(self, *, alvo_id: str, link: dict[str, Any], objective: str) -> str:
        evidences = link.get("evidencias", [])[:MAX_EVIDENCES_PER_PROMPT]
        evidence_lines = []
        for index, evidence in enumerate(evidences, start=1):
            text = (evidence.get("texto") or "").replace("\n", " ").strip()[:MAX_EVIDENCE_TEXT_CHARS]
            evidence_lines.append(
                "\n".join(
                    [
                        f"Evidencia {index}:",
                        f"- chunk_id: {evidence.get('chunk_id')}",
                        f"- fonte: {evidence.get('fonte')}",
                        f"- data: {evidence.get('data')}",
                        f"- regra: {evidence.get('regra')}",
                        f"- trecho: {text}",
                    ]
                )
            )

        return "\n\n".join(
            [
                "Voce e um assistente local de RAG para um Buscador OSINT Automatizado da PCDF.",
                "Explique em portugues do Brasil um vinculo ja inferido por regras deterministicas. "
                "Nao decida se o vinculo existe; apenas explique por que o sistema o sinalizou.",
                "Use somente as evidencias fornecidas. Se algo nao estiver nas evidencias, "
                "diga que nao foi possivel afirmar.",
                "Marque a conclusao como preliminar e propria para revisao humana. "
                "Nao inclua dados sensiveis alem do necessario.",
                f"Objetivo do projeto: {objective}",
                f"Alvo investigativo: {alvo_id}",
                "Vinculo inferido:",
                f"- pessoa_id: {link.get('pessoa_id')}",
                f"- nome: {link.get('nome')}",
                f"- tipo: {link.get('tipo_vinculo')}",
                f"- score: {link.get('score_vinculo')}",
                f"- regras: {', '.join(link.get('regras', []))}",
                f"- fontes distintas: {', '.join(link.get('fontes_distintas', []))}",
                f"- contextos comuns: {', '.join(link.get('contextos_comuns', []))}",
                "Evidencias:",
                "\n\n".join(evidence_lines) if evidence_lines else "Nenhuma evidencia textual fornecida.",
                "Responda em ate 2 paragrafos curtos, com linguagem tecnica e cautelosa.",
            ]
        )

    def _build_post_prompt(self, *, alvo_id: str, chunk: dict[str, Any], objective: str) -> str:
        metadata = chunk.get("metadata") or {}
        chunk_attribution = source_attribution(chunk)
        entities = chunk.get("entities") or []
        entity_lines = [
            f"- {entity.get('name') or entity.get('texto')} ({entity.get('type') or entity.get('tipo')})"
            for entity in entities[:12]
            if entity.get("name") or entity.get("texto")
        ]
        text = (chunk.get("text") or "").replace("\n", " ").strip()[:MAX_POST_TEXT_CHARS]

        return "\n\n".join(
            [
                "Voce e um assistente local de RAG para um Buscador OSINT Automatizado da PCDF.",
                "Explique em portugues do Brasil o conteudo de uma postagem coletada por scraper. "
                "Nao acrescente fatos externos e nao trate a postagem como verdade comprovada.",
                "Use somente o texto e metadados fornecidos. Indique que a interpretacao e preliminar "
                "e propria para revisao humana.",
                f"Objetivo do projeto: {objective}",
                f"Alvo investigativo: {alvo_id}",
                "Metadados da postagem:",
                f"- chunk_id: {chunk.get('chunk_id')}",
                f"- source_id: {chunk.get('source_id')}",
                f"- fonte: {chunk.get('fonte')}",
                f"- data: {chunk.get('data_criacao')}",
                f"- url: {metadata.get('url') or metadata.get('source_url') or metadata.get('link')}",
                "Atribuicao obrigatoria da origem:",
                f"- descricao: {chunk_attribution['descricao']}",
                f"- rede_social: {chunk_attribution['fonte']}",
                f"- usuario_rede_social: {chunk_attribution['usuario']}",
                f"- url: {chunk_attribution['url']}",
                "Entidades detectadas:",
                "\n".join(entity_lines) if entity_lines else "Nenhuma entidade detectada.",
                "Texto da postagem:",
                text or "Nenhum texto disponivel.",
                "Responda em ate 2 paragrafos curtos: primeiro sintetize o conteudo; depois aponte "
                "possivel relevancia para o dossie e cautelas de interpretacao. "
                "A resposta deve citar explicitamente a atribuicao da origem, por exemplo: "
                "'informacao retirada do usuario @fulano do instagram'.",
            ]
        )

    def _build_summary_prompt(
        self,
        *,
        alvo_id: str,
        chunks: list[dict[str, Any]],
        links: list[dict[str, Any]],
        objective: str,
        target_name: str | None = None,
    ) -> str:
        chunk_lines = []
        for index, chunk in enumerate(chunks[:MAX_SUMMARY_CHUNKS], start=1):
            text = (chunk.get("text") or "").replace("\n", " ").strip()[:MAX_SUMMARY_TEXT_CHARS]
            chunk_lines.append(
                "\n".join(
                    [
                        f"Trecho {index}:",
                        f"- chunk_id: {chunk.get('chunk_id')}",
                        f"- fonte: {chunk.get('fonte')}",
                        f"- data: {chunk.get('data_criacao')}",
                        f"- texto: {text}",
                    ]
                )
            )

        link_lines = []
        for index, link in enumerate(links[:MAX_SUMMARY_LINKS], start=1):
            link_lines.append(
                "\n".join(
                    [
                        f"Vinculo {index}:",
                        f"- pessoa_id: {link.get('pessoa_id')}",
                        f"- nome: {link.get('nome')}",
                        f"- tipo: {link.get('tipo_vinculo')}",
                        f"- score: {link.get('score_vinculo')}",
                        f"- regras: {', '.join(link.get('regras', []))}",
                        f"- fontes distintas: {', '.join(link.get('fontes_distintas', []))}",
                    ]
                )
            )

        return "\n\n".join(
            [
                "Voce redige resumos investigativos em portugues do Brasil para um dossie OSINT preliminar.",
                "Use somente os trechos e vinculos fornecidos. Nao acrescente fatos externos.",
                "Seja cauteloso: diferencie fatos coletados, correlacoes inferidas e pontos para revisao humana.",
                "Nao inclua dados sensiveis alem do necessario.",
                "Nao descreva o sistema, o projeto, a PCDF nem o escopo da ferramenta — foque no alvo e nos achados.",
                f"Identificador tecnico do alvo: {alvo_id}",
                f"Nome do alvo investigado: {target_name}" if target_name else "Nome do alvo investigado: nao informado",
                "Trechos recuperados pelo RAG:",
                "\n\n".join(chunk_lines) if chunk_lines else "Nenhum trecho textual recuperado.",
                "Vinculos inferidos por regras deterministicas:",
                "\n\n".join(link_lines) if link_lines else "Nenhum vinculo inferido.",
                "Responda em 2 a 4 paragrafos curtos, com linguagem tecnica e adequada a revisao humana.",
                "Formato: texto corrido em portugues, SEM markdown (sem **, __, #, listas com - ou *).",
                "Use titulos em linha propria terminados com dois pontos, por exemplo: Resumo Executivo:",
            ]
        )
