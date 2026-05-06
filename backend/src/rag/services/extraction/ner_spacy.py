import hashlib
import re
import time
from dataclasses import dataclass, field
from datetime import date
from itertools import combinations
from typing import Any
from unicodedata import normalize

import spacy
import structlog
from spacy.language import Language
from spacy.matcher import Matcher
from spacy.tokens import Doc, Token

logger = structlog.get_logger(__name__)

SPACY_LABEL_MAPPING = {
    "PER": "pessoa",
    "PERSON": "pessoa",
    "ORG": "organizacao",
    "LOC": "local",
    "GPE": "local",
}

STRUCTURED_TYPE_MAPPING = {
    "pessoa": "PERSON",
    "organizacao": "ORG",
    "local": "LOCATION",
    "vulgo": "ALIAS",
    "faccao": "GROUP",
}

ENTITY_ID_PREFIX = {
    "PERSON": "person",
    "ORG": "org",
    "LOCATION": "loc",
    "ALIAS": "alias",
    "GROUP": "group",
}

VULGO_TRIGGERS = {
    "vulgo",
    "apelidado",
    "apelidada",
}


@dataclass
class AggregatedEntity:
    texto: str
    tipo: str
    frequencia: int = 0
    fontes_distintas: set[str] = field(default_factory=set)
    primeiro_registro: date | None = None
    ultimo_registro: date | None = None
    chunks_ids: set[str] = field(default_factory=set)


class EntityExtractor:
    """Extracts and aggregates named entities from indexed chunks."""

    def __init__(self, model_name: str = "pt_core_news_lg", nlp: Language | None = None) -> None:
        self.model_name = model_name
        self.nlp = nlp or self._load_nlp(model_name)
        self.matcher = Matcher(self.nlp.vocab)
        self._register_patterns()

    def _load_nlp(self, model_name: str) -> Language:
        try:
            logger.info("loading_spacy_model", model_name=model_name)
            return spacy.load(model_name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed_to_load_spacy_model_fallback_blank", model_name=model_name, error=str(exc))
            return spacy.blank("pt")

    def _register_patterns(self) -> None:
        self.matcher.add(
            "VULGO",
            [
                [{"LOWER": {"IN": sorted(VULGO_TRIGGERS)}}],
                [{"LOWER": "conhecido"}, {"LOWER": "como"}],
                [{"LOWER": "conhecida"}, {"LOWER": "como"}],
            ],
        )
        self.matcher.add(
            "FACCAO",
            [
                [{"LOWER": {"IN": ["faccao", "facção", "gangue", "grupo"]}}, {"IS_UPPER": True, "IS_ALPHA": True}],
                [
                    {"LOWER": {"IN": ["faccao", "facção", "gangue", "grupo"]}},
                    {"LOWER": {"IN": ["criminoso", "criminosa"]}, "OP": "?"},
                    {"IS_UPPER": True, "IS_ALPHA": True},
                ],
            ],
        )

    def extract(self, chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        entities: list[dict[str, Any]] = []
        ner_start = time.perf_counter()
        parsed_chunks: list[tuple[dict[str, Any], Doc]] = []

        for chunk in chunks:
            try:
                doc = self.nlp(chunk["text"])
                parsed_chunks.append((chunk, doc))
                entities.extend(self._extract_spacy_entities(doc, chunk))
            except Exception as exc:  # noqa: BLE001
                logger.error("chunk_ner_failed", chunk_id=self._chunk_id(chunk), error=str(exc))

        ner_elapsed = time.perf_counter() - ner_start
        logger.info("[EXTRACTION] NER", duration_s=round(ner_elapsed, 4))

        matching_start = time.perf_counter()
        for chunk, doc in parsed_chunks:
            try:
                entities.extend(self._extract_custom_entities(doc, chunk))
            except Exception as exc:  # noqa: BLE001
                logger.error("chunk_matching_failed", chunk_id=self._chunk_id(chunk), error=str(exc))

        matching_elapsed = time.perf_counter() - matching_start
        logger.info("[EXTRACTION] Matching", duration_s=round(matching_elapsed, 4))

        dedup_start = time.perf_counter()
        aggregated_entities = self._aggregate_entities(entities)
        dedup_elapsed = time.perf_counter() - dedup_start
        logger.info("[EXTRACTION] Deduplication", duration_s=round(dedup_elapsed, 4))

        total_elapsed = max(ner_elapsed + matching_elapsed + dedup_elapsed, 1e-9)
        dedup_rate = 0.0 if not entities else 1 - (len(aggregated_entities) / len(entities))
        logger.info(
            "extraction_metrics",
            total_raw_entities=len(entities),
            total_entities=len(aggregated_entities),
            entities_per_second=round(len(aggregated_entities) / total_elapsed, 4),
            deduplication_rate=round(dedup_rate, 4),
        )

        return aggregated_entities

    def extract_for_target(self, alvo_id: str, chunks: list[dict[str, Any]]) -> dict[str, Any]:
        entities = self.extract(chunks)
        return {
            "alvo_id": alvo_id,
            "total_entidades": len(entities),
            "entidades": entities,
        }

    def enrich_chunks(self, chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Adds entities, simple rule-based relations and rag_text to each chunk."""
        enriched_chunks = []

        for chunk in chunks:
            try:
                raw_entities = self._extract_chunk_entities(chunk)
                entities = self._dedupe_chunk_entities(raw_entities)
                relations = self._build_relations(chunk, entities)
                enriched_chunk = {
                    **chunk,
                    "entities": entities,
                    "relations": relations,
                    "rag_text": self._build_rag_text(chunk, entities, relations),
                }
                enriched_chunks.append(enriched_chunk)
            except Exception as exc:  # noqa: BLE001
                logger.error("chunk_enrichment_failed", chunk_id=self._chunk_id(chunk), error=str(exc))
                enriched_chunks.append(
                    {
                        **chunk,
                        "entities": chunk.get("entities", []),
                        "relations": chunk.get("relations", []),
                        "rag_text": chunk.get("rag_text") or chunk.get("text", ""),
                    }
                )

        logger.info("chunks_enriched", total_chunks=len(enriched_chunks))
        return enriched_chunks

    def _extract_chunk_entities(self, chunk: dict[str, Any]) -> list[dict[str, Any]]:
        doc = self.nlp(chunk["text"])
        raw_entities = self._extract_spacy_entities(doc, chunk)
        raw_entities.extend(self._extract_custom_entities(doc, chunk))
        return raw_entities

    def _extract_spacy_entities(self, doc: Doc, chunk: dict[str, Any]) -> list[dict[str, Any]]:
        extracted = []
        for ent in doc.ents:
            entity_type = SPACY_LABEL_MAPPING.get(ent.label_)
            if not entity_type:
                continue
            extracted.append(self._build_entity(ent.text, entity_type, chunk))
        return extracted

    def _extract_custom_entities(self, doc: Doc, chunk: dict[str, Any]) -> list[dict[str, Any]]:
        extracted = []
        for match_id, start, end in self.matcher(doc):
            label = self.nlp.vocab.strings[match_id]
            if label == "VULGO":
                text = self._consume_alias(doc, end)
                if text:
                    extracted.append(self._build_entity(text, "vulgo", chunk))
            elif label == "FACCAO":
                text = self._consume_faction(doc, start, end)
                if text:
                    extracted.append(self._build_entity(text, "faccao", chunk))
        return extracted

    def _consume_alias(self, doc: Doc, start: int) -> str | None:
        tokens: list[str] = []
        for token in doc[start : min(len(doc), start + 4)]:
            if token.is_punct:
                break
            if self._is_alias_token(token):
                tokens.append(token.text)
                continue
            if tokens:
                break
        return " ".join(tokens).strip() or None

    def _consume_faction(self, doc: Doc, start: int, end: int) -> str | None:
        span = doc[start:end]
        for token in reversed(span):
            if token.is_upper and token.is_alpha:
                return token.text.strip()

        for token in doc[end : min(len(doc), end + 2)]:
            if token.is_upper and token.is_alpha:
                return token.text.strip()

        return None

    def _is_alias_token(self, token: Token) -> bool:
        return bool(token.is_alpha and (token.is_title or token.is_upper or token.text[0].isupper()))

    def _build_entity(self, text: str, entity_type: str, chunk: dict[str, Any]) -> dict[str, Any]:
        metadata = chunk.get("metadata", {})
        return {
            "texto": self._clean_text(text),
            "tipo": entity_type,
            "fonte": metadata.get("fonte"),
            "data_registro": metadata.get("data") or metadata.get("data_criacao"),
            "chunk_id": self._chunk_id(chunk),
            "alvo_id": metadata.get("alvo_id"),
        }

    def _dedupe_chunk_entities(self, entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
        deduped: dict[tuple[str, str], dict[str, Any]] = {}
        for entity in entities:
            structured_type = STRUCTURED_TYPE_MAPPING[entity["tipo"]]
            name = entity["texto"]
            key = (structured_type, self._normalize(name))
            if key in deduped:
                continue

            deduped[key] = {
                "entity_id": self._structured_entity_id(structured_type, name),
                "name": name,
                "type": structured_type,
                "aliases": [name.split()[0]] if structured_type == "PERSON" and " " in name else [],
            }

        return sorted(deduped.values(), key=lambda item: (item["type"], item["name"]))

    def _build_relations(self, chunk: dict[str, Any], entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
        persons = [entity for entity in entities if entity["type"] == "PERSON"]
        locations = [entity for entity in entities if entity["type"] == "LOCATION"]
        organizations = [entity for entity in entities if entity["type"] in {"ORG", "GROUP"}]

        relations = []
        for source, target in combinations(persons, 2):
            relations.append(self._relation(chunk, "APARECE_COM", source, target, 0.72))

        for person in persons:
            for location in locations:
                relations.append(self._relation(chunk, "LOCALIZADO_EM", person, location, 0.78))
            for organization in organizations:
                relations.append(self._relation(chunk, "CITADO_COM", person, organization, 0.68))

        return relations

    def _relation(
        self,
        chunk: dict[str, Any],
        relation_type: str,
        source: dict[str, Any],
        target: dict[str, Any],
        confidence: float,
    ) -> dict[str, Any]:
        chunk_id = self._chunk_id(chunk)
        source_id = chunk.get("source_id") or chunk.get("metadata", {}).get("source_id")
        relation_key = f"{chunk_id}:{relation_type}:{source['entity_id']}:{target['entity_id']}"
        return {
            "relation_id": f"rel_{self._short_hash(relation_key)}",
            "type": relation_type,
            "source_entity_id": source["entity_id"],
            "target_entity_id": target["entity_id"],
            "evidence_text": self._evidence_text(chunk["text"], source["name"], target["name"]),
            "confidence": confidence,
            "source_id": source_id,
            "chunk_id": chunk_id,
        }

    def _build_rag_text(
        self,
        chunk: dict[str, Any],
        entities: list[dict[str, Any]],
        relations: list[dict[str, Any]],
    ) -> str:
        entity_text = ", ".join(f"{entity['name']} [{entity['entity_id']}]" for entity in entities)
        entity_names = {entity["entity_id"]: entity["name"] for entity in entities}
        relation_text = "; ".join(
            f"{entity_names.get(relation['source_entity_id'])} {relation['type']} "
            f"{entity_names.get(relation['target_entity_id'])}"
            for relation in relations
        )

        parts = []
        if entity_text:
            parts.append(f"Entidades: {entity_text}.")
        if relation_text:
            parts.append(f"Relações: {relation_text}.")
        parts.append(f"Evidência: {chunk['text']}")
        return " ".join(parts)

    def _evidence_text(self, text: str, source_name: str, target_name: str) -> str:
        source_pos = text.lower().find(source_name.lower())
        target_pos = text.lower().find(target_name.lower())
        if source_pos == -1 or target_pos == -1:
            return text[:240]

        start = max(min(source_pos, target_pos) - 40, 0)
        end = min(max(source_pos + len(source_name), target_pos + len(target_name)) + 40, len(text))
        return text[start:end].strip()

    def _aggregate_entities(self, entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
        grouped: dict[tuple[str, str], AggregatedEntity] = {}

        for entity in entities:
            normalized = self._normalize(entity["texto"])
            if not normalized:
                continue
            key = (entity["tipo"], normalized)
            if key not in grouped:
                grouped[key] = AggregatedEntity(texto=entity["texto"], tipo=entity["tipo"])

            current = grouped[key]
            current.frequencia += 1

            if entity.get("fonte"):
                current.fontes_distintas.add(entity["fonte"])
            if entity.get("chunk_id"):
                current.chunks_ids.add(entity["chunk_id"])

            entity_date = self._parse_date(entity.get("data_registro"))
            if entity_date:
                if current.primeiro_registro is None or entity_date < current.primeiro_registro:
                    current.primeiro_registro = entity_date
                if current.ultimo_registro is None or entity_date > current.ultimo_registro:
                    current.ultimo_registro = entity_date

        serialized = []
        for normalized_key, current in grouped.items():
            serialized.append(
                {
                    "id": self._entity_id(current.tipo, normalized_key[1]),
                    "texto": current.texto,
                    "tipo": current.tipo,
                    "frequencia": current.frequencia,
                    "fontes_distintas": sorted(current.fontes_distintas),
                    "primeiro_registro": current.primeiro_registro.isoformat() if current.primeiro_registro else None,
                    "ultimo_registro": current.ultimo_registro.isoformat() if current.ultimo_registro else None,
                    "chunks_ids": sorted(current.chunks_ids),
                }
            )

        serialized.sort(key=lambda item: (-item["frequencia"], item["texto"]))
        return serialized

    def _chunk_id(self, chunk: dict[str, Any]) -> str:
        if chunk.get("chunk_id"):
            return str(chunk["chunk_id"])

        metadata = chunk.get("metadata", {})
        if metadata.get("chunk_id"):
            return str(metadata["chunk_id"])

        scrap_id = metadata.get("scrap_id", "unknown")
        chunk_index = metadata.get("chunk_index", 0)
        return f"{scrap_id}_{chunk_index}"

    def _entity_id(self, entity_type: str, normalized_text: str) -> str:
        digest = hashlib.md5(f"{entity_type}:{normalized_text}".encode(), usedforsecurity=False).hexdigest()[:12]
        return f"ent_{digest}"

    def _structured_entity_id(self, entity_type: str, name: str) -> str:
        prefix = ENTITY_ID_PREFIX[entity_type]
        return f"{prefix}_{self._slug(name)}_{self._short_hash(f'{entity_type}:{self._normalize(name)}')}"

    def _short_hash(self, value: str) -> str:
        return hashlib.md5(value.encode(), usedforsecurity=False).hexdigest()[:8]

    def _slug(self, value: str) -> str:
        ascii_value = normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
        slug = re.sub(r"[^a-z0-9]+", "_", ascii_value.lower()).strip("_")
        return slug or "entity"

    def _clean_text(self, text: str) -> str:
        return " ".join(text.strip().split())

    def _normalize(self, text: str) -> str:
        return self._clean_text(text).lower()

    def _parse_date(self, raw_date: str | None) -> date | None:
        if not raw_date:
            return None
        try:
            return date.fromisoformat(raw_date[:10])
        except ValueError:
            return None
