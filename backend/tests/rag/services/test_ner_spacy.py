import spacy

from src.rag.services.extraction.ner_spacy import EntityExtractor


def build_test_nlp():
    nlp = spacy.blank("pt")
    ruler = nlp.add_pipe("entity_ruler")
    ruler.add_patterns(
        [
            {"label": "PER", "pattern": [{"LOWER": "joão"}, {"LOWER": "silva"}]},
            {"label": "ORG", "pattern": [{"LOWER": "empresa"}, {"TEXT": "X"}]},
            {"label": "LOC", "pattern": [{"LOWER": "brasília"}]},
        ]
    )
    return nlp


def test_extracts_standard_and_custom_entities():
    extractor = EntityExtractor(nlp=build_test_nlp())
    chunks = [
        {
            "text": "João Silva, vulgo Alemão, integra a facção PCC em Brasília. Empresa X monitora o caso.",
            "metadata": {
                "fonte": "instagram",
                "data": "2024-04-20",
                "alvo_id": "alvo_123",
                "scrap_id": "scrap_1",
                "chunk_index": 0,
            },
        }
    ]

    result = extractor.extract_for_target("alvo_123", chunks)

    assert result["alvo_id"] == "alvo_123"
    assert result["total_entidades"] == 5
    tipos = {entity["tipo"] for entity in result["entidades"]}
    textos = {entity["texto"] for entity in result["entidades"]}

    assert {"pessoa", "organizacao", "local", "vulgo", "faccao"} <= tipos
    assert {"João Silva", "Empresa X", "Brasília", "Alemão", "PCC"} <= textos


def test_deduplicates_entities_case_insensitively():
    extractor = EntityExtractor(nlp=build_test_nlp())
    chunks = [
        {
            "text": "João Silva foi visto na Empresa X.",
            "metadata": {
                "fonte": "instagram",
                "data": "2024-03-15",
                "alvo_id": "alvo_123",
                "scrap_id": "scrap_1",
                "chunk_index": 0,
            },
        },
        {
            "text": "joão silva apareceu novamente.",
            "metadata": {
                "fonte": "jusbrasil",
                "data": "2024-04-20",
                "alvo_id": "alvo_123",
                "scrap_id": "scrap_2",
                "chunk_index": 1,
            },
        },
    ]

    result = extractor.extract_for_target("alvo_123", chunks)
    person = next(entity for entity in result["entidades"] if entity["tipo"] == "pessoa")

    assert person["frequencia"] == 2
    assert person["fontes_distintas"] == ["instagram", "jusbrasil"]
    assert person["primeiro_registro"] == "2024-03-15"
    assert person["ultimo_registro"] == "2024-04-20"
    assert person["chunks_ids"] == ["scrap_1_0", "scrap_2_1"]


def test_chunk_failure_does_not_interrupt_extraction():
    extractor = EntityExtractor(nlp=build_test_nlp())
    chunks = [
        {
            "text": "João Silva na Empresa X.",
            "metadata": {"fonte": "instagram", "data": "2024-04-20", "scrap_id": "scrap_1", "chunk_index": 0},
        },
        {
            "metadata": {"fonte": "instagram", "data": "2024-04-20", "scrap_id": "scrap_2", "chunk_index": 1},
        },
    ]

    entities = extractor.extract(chunks)

    assert any(entity["texto"] == "João Silva" for entity in entities)


def test_enrich_chunks_adds_entities_relations_and_rag_text():
    extractor = EntityExtractor(nlp=build_test_nlp())
    chunks = [
        {
            "chunk_id": "scrap_1_chunk_000",
            "source_id": "scrap_1",
            "source_type": "rede_social",
            "text": "João Silva foi visto com Maria Souza em Brasília.",
            "metadata": {"fonte": "instagram", "data": "2024-04-20", "scrap_id": "scrap_1", "chunk_index": 0},
        }
    ]
    ruler = extractor.nlp.get_pipe("entity_ruler")
    ruler.add_patterns([{"label": "PER", "pattern": [{"LOWER": "maria"}, {"LOWER": "souza"}]}])

    enriched = extractor.enrich_chunks(chunks)

    chunk = enriched[0]
    entity_types = {entity["type"] for entity in chunk["entities"]}
    relation_types = {relation["type"] for relation in chunk["relations"]}

    assert {"PERSON", "LOCATION"} <= entity_types
    assert {"APARECE_COM", "LOCALIZADO_EM"} <= relation_types
    assert "Entidades:" in chunk["rag_text"]
    assert "Relações:" in chunk["rag_text"]
    assert "Evidência:" in chunk["rag_text"]
