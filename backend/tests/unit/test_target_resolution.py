import pytest

from src.dossier.target_resolution import resolve_investigation_display_name

pytestmark = pytest.mark.unit


class TestResolveInvestigationDisplayName:
    def test_prefers_name_criterion(self) -> None:
        assert (
            resolve_investigation_display_name(
                criteria=[
                    {"criterion_type": "cpf", "criterion_value": "12345678901"},
                    {"criterion_type": "name", "criterion_value": "Lazaro Barbosa de Sousa"},
                ],
                legacy_query="name=Lazaro Barbosa de Sousa | cpf=12345678901",
            )
            == "Lazaro Barbosa de Sousa"
        )

    def test_parses_legacy_query_when_criteria_missing(self) -> None:
        assert (
            resolve_investigation_display_name(
                legacy_query="name=Joana da Silva | cpf=11122233344",
            )
            == "Joana da Silva"
        )

    def test_accepts_plain_legacy_query(self) -> None:
        assert resolve_investigation_display_name(legacy_query="Joao Silva") == "Joao Silva"

    def test_falls_back_to_highest_confidence_person(self) -> None:
        assert (
            resolve_investigation_display_name(
                persons=[
                    {"full_name_normalized": "Maria Souza", "confidence_score": 0.4},
                    {"first_name": "Joao", "surname": "Silva", "confidence_score": 0.9},
                ],
            )
            == "Joao Silva"
        )

    def test_returns_none_for_wildcard_query(self) -> None:
        assert resolve_investigation_display_name(legacy_query="*") is None

    def test_returns_none_when_only_non_name_criteria(self) -> None:
        assert (
            resolve_investigation_display_name(
                criteria=[{"criterion_type": "cpf", "criterion_value": "12345678901"}],
            )
            is None
        )
