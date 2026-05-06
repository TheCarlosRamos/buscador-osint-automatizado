from collections import defaultdict
from itertools import combinations
from typing import Any

CONTEXT_ENTITY_TYPES = {"ORG", "GROUP", "LOCATION"}


class LinkInferenceRules:
    """Deterministic RF06 rules over enriched chunks indexed in Qdrant."""

    def evaluate(
        self,
        chunks: list[dict[str, Any]],
        *,
        target_entity_id: str | None = None,
        target_name: str | None = None,
    ) -> dict[str, dict[str, Any]]:
        candidates: dict[str, dict[str, Any]] = {}
        target_id = self._resolve_target_id(chunks, target_entity_id, target_name)

        self._apply_cooccurrence_rule(chunks, candidates, target_id)
        self._apply_common_context_rule(chunks, candidates, target_id)
        return candidates

    def _apply_cooccurrence_rule(
        self,
        chunks: list[dict[str, Any]],
        candidates: dict[str, dict[str, Any]],
        target_id: str | None,
    ) -> None:
        for chunk in chunks:
            persons = self._entities_by_type(chunk, "PERSON")
            if len(persons) < 2 and not target_id:
                continue

            pairs = self._person_pairs(persons, target_id)
            for source, candidate in pairs:
                evidence = self._evidence(chunk, "co_ocorrencia")
                current = self._candidate(candidates, candidate)
                current["rule_hits"].append("co_ocorrencia")
                current["evidencias"].append(evidence)
                current["fontes_distintas"].add(evidence.get("fonte"))
                if source:
                    current["related_entities"].add(source["entity_id"])

    def _apply_common_context_rule(
        self,
        chunks: list[dict[str, Any]],
        candidates: dict[str, dict[str, Any]],
        target_id: str | None,
    ) -> None:
        person_contexts: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"entity": None, "contexts": set(), "fontes": set(), "datas": set(), "evidencias": []}
        )

        for chunk in chunks:
            contexts = self._context_keys(chunk)
            if not contexts:
                continue

            fonte = chunk.get("fonte")
            data = chunk.get("data_criacao")
            evidence = self._evidence(chunk, "contexto_comum")
            for person in self._entities_by_type(chunk, "PERSON"):
                current = person_contexts[person["entity_id"]]
                current["entity"] = person
                current["contexts"].update(contexts)
                if fonte:
                    current["fontes"].add(fonte)
                if data:
                    current["datas"].add(data)
                current["evidencias"].append(evidence)

        if target_id:
            target_context = person_contexts.get(target_id)
            if not target_context:
                return

            for person_id, data in person_contexts.items():
                if person_id == target_id:
                    continue
                common_contexts = data["contexts"] & target_context["contexts"]
                if not common_contexts:
                    continue
                self._add_context_hits(candidates, data, common_contexts, target_context)
            return

        context_to_people: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for data in person_contexts.values():
            for context in data["contexts"]:
                context_to_people[context].append(data)

        for context, people in context_to_people.items():
            if len(people) < 2:
                continue
            for data in people:
                current_entity_id = data["entity"]["entity_id"]
                peers = {
                    peer["entity"]["entity_id"]
                    for peer in people
                    if peer["entity"]["entity_id"] != current_entity_id
                }
                self._add_context_hits(candidates, data, {context}, None, peers)

    def _add_context_hits(
        self,
        candidates: dict[str, dict[str, Any]],
        person_context: dict[str, Any],
        common_contexts: set[str],
        target_context: dict[str, Any] | None,
        peers: set[str] | None = None,
    ) -> None:
        current = self._candidate(candidates, person_context["entity"])
        current["rule_hits"].append("contexto_comum")
        current["contextos_comuns"].update(common_contexts)
        current["evidencias"].extend(person_context["evidencias"][:2])
        current["fontes_distintas"].update(person_context["fontes"])

        if peers:
            current["related_entities"].update(peers)
        if target_context:
            if person_context["fontes"] & target_context["fontes"]:
                current["rule_hits"].append("mesma_fonte")
            if person_context["datas"] & target_context["datas"]:
                current["rule_hits"].append("mesma_data")

    def _candidate(self, candidates: dict[str, dict[str, Any]], entity: dict[str, Any]) -> dict[str, Any]:
        entity_id = entity["entity_id"]
        if entity_id not in candidates:
            candidates[entity_id] = {
                "pessoa_id": entity_id,
                "nome": entity["name"],
                "rule_hits": [],
                "fontes_distintas": set(),
                "contextos_comuns": set(),
                "related_entities": set(),
                "evidencias": [],
            }
        return candidates[entity_id]

    def _person_pairs(
        self,
        persons: list[dict[str, Any]],
        target_id: str | None,
    ) -> list[tuple[dict[str, Any] | None, dict[str, Any]]]:
        if target_id:
            target = next((person for person in persons if person["entity_id"] == target_id), None)
            if not target:
                return []
            return [(target, person) for person in persons if person["entity_id"] != target_id]

        pairs = list(combinations(persons, 2))
        return [(source, target) for source, target in pairs] + [(target, source) for source, target in pairs]

    def _entities_by_type(self, chunk: dict[str, Any], entity_type: str) -> list[dict[str, Any]]:
        return [entity for entity in chunk.get("entities", []) if entity.get("type") == entity_type]

    def _context_keys(self, chunk: dict[str, Any]) -> set[str]:
        return {
            f"{entity['type']}:{entity['entity_id']}"
            for entity in chunk.get("entities", [])
            if entity.get("type") in CONTEXT_ENTITY_TYPES and entity.get("entity_id")
        }

    def _evidence(self, chunk: dict[str, Any], rule: str) -> dict[str, Any]:
        return {
            "chunk_id": chunk.get("chunk_id"),
            "source_id": chunk.get("source_id"),
            "fonte": chunk.get("fonte"),
            "data": chunk.get("data_criacao"),
            "regra": rule,
            "texto": (chunk.get("text") or "")[:500],
        }

    def _resolve_target_id(
        self,
        chunks: list[dict[str, Any]],
        target_entity_id: str | None,
        target_name: str | None,
    ) -> str | None:
        if target_entity_id:
            return target_entity_id
        if not target_name:
            return None

        normalized_target_name = self._normalize(target_name)
        for chunk in chunks:
            for entity in chunk.get("entities", []):
                if entity.get("type") == "PERSON" and self._normalize(entity.get("name", "")) == normalized_target_name:
                    return entity.get("entity_id")
        return None

    def _normalize(self, text: str) -> str:
        return " ".join(text.lower().split())
