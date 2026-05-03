"""Unit tests for :mod:`src.etl.name_parsing` (issue #55).

Covers Brazilian-shaped names: particles (de / da / do / dos / das),
suffixes (Filho / Neto / Jr / Junior / II), titles (Dr. / Sr.), single-
name inputs, and pathological whitespace / casing.
"""

from __future__ import annotations

import pytest

from src.etl.name_parsing import NameComponents, parse_brazilian_name


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # 1. Single name. No surname, no suffix.
        (
            "Ana",
            NameComponents(first="Ana"),
        ),
        # 2. Title + first only.
        (
            "Dr. João",
            NameComponents(title="Dr.", first="João"),
        ),
        # 3. Particle in the middle. nameparser already attaches "da"
        #    to last; we keep that.
        (
            "João da Silva",
            NameComponents(first="João", surname="da Silva"),
        ),
        # 4. Multi-particle "dos".
        (
            "Maria dos Santos",
            NameComponents(first="Maria", surname="dos Santos"),
        ),
        # 5. Particle + multi-word surname.
        (
            "Pedro de Almeida Silva",
            NameComponents(first="Pedro", surname="de Almeida Silva"),
        ),
        # 6. Suffix peeled from a single-segment last.
        (
            "João Silva Filho",
            NameComponents(first="João", surname="Silva", suffix="Filho"),
        ),
        # 7. Title + first + middle + particle-surname + suffix.
        #    The 10+-edge-case the acceptance criterion specifically
        #    calls out.
        (
            "Dr. João Pedro da Silva Filho",
            NameComponents(
                title="Dr.",
                first="João",
                middle="Pedro",
                surname="da Silva",
                suffix="Filho",
            ),
        ),
        # 8. Single-name input that LOOKS like a suffix. We don't
        #    manufacture a suffix when there's nothing else to attach
        #    it to — "Filho" stays as the first name.
        (
            "Filho",
            NameComponents(first="Filho"),
        ),
        # 9. Compound first name + particle surname. Mirrors the
        #    fixture in test_etl_normalize.py.
        (
            "Ana Beatriz da Silva",
            NameComponents(first="Ana", middle="Beatriz", surname="da Silva"),
        ),
        # 10. All-uppercase input. Case is normalised; particles stay
        #     lowercase per the existing normalize_name rules.
        (
            "MARIA DOS SANTOS",
            NameComponents(first="Maria", surname="dos Santos"),
        ),
        # 11. Empty string. Every field is empty.
        (
            "",
            NameComponents(),
        ),
        # 12. Whitespace garbage.
        (
            "  João   Silva  ",
            NameComponents(first="João", surname="Silva"),
        ),
        # 13. Junior suffix in canonical form.
        (
            "Carlos Mendes Junior",
            NameComponents(first="Carlos", surname="Mendes", suffix="Junior"),
        ),
        # 14. Roman numeral suffix.
        (
            "Pedro Santos II",
            NameComponents(first="Pedro", surname="Santos", suffix="II"),
        ),
    ],
)
def test_parse_brazilian_name_handles_canonical_cases(raw: str, expected: NameComponents):
    assert parse_brazilian_name(raw) == expected


@pytest.mark.unit
class TestEdgeCases:
    def test_non_string_input_returns_empty_components(self):
        # Defensive: a stray None or int from upstream shouldn't crash
        # the ETL pipeline mid-load.
        assert parse_brazilian_name(None) == NameComponents()  # type: ignore[arg-type]
        assert parse_brazilian_name(123) == NameComponents()  # type: ignore[arg-type]

    def test_to_dict_emits_none_for_empty_strings(self):
        """Person columns are nullable; the helper translates empty
        components to ``None`` so the DB holds NULL rather than ''."""
        components = parse_brazilian_name("João da Silva")
        result = components.to_dict()
        assert result["first_name"] == "João"
        assert result["surname"] == "da Silva"
        # Middle / suffix were empty in the parsed form.
        assert result["middle_names"] is None
        assert result["suffix"] is None

    def test_components_are_frozen(self):
        """The dataclass is frozen — accidental mutation breaks loudly."""
        components = parse_brazilian_name("João Silva")
        with pytest.raises((AttributeError, TypeError)):
            components.first = "Pedro"  # type: ignore[misc]
