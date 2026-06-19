"""Unit tests for :mod:`src.orchestration.validators` (issue #21)."""

from __future__ import annotations

import pytest

from src.orchestration.validators import (
    InvalidCPFError,
    InvalidInquiryNumberError,
    validate_cpf,
    validate_inquiry_number,
)


@pytest.mark.unit
class TestValidateCpf:
    # Known-good Brazilian CPF (publicly available test value).
    _GOOD_CPF = "11144477735"

    def test_valid_cpf_returns_canonical_digits(self):
        assert validate_cpf(self._GOOD_CPF) == self._GOOD_CPF

    def test_strips_formatting(self):
        formatted = "111.444.777-35"
        assert validate_cpf(formatted) == self._GOOD_CPF

    def test_rejects_short_cpf(self):
        with pytest.raises(InvalidCPFError, match="11 digits"):
            validate_cpf("12345")

    def test_rejects_long_cpf(self):
        with pytest.raises(InvalidCPFError, match="11 digits"):
            validate_cpf("123456789012")

    def test_rejects_repdigit_cpf_even_when_check_digits_match(self):
        # ``11111111111`` has internally-consistent check digits but is
        # rejected by Receita Federal — pin that we reject too.
        with pytest.raises(InvalidCPFError, match="all identical"):
            validate_cpf("11111111111")

    def test_rejects_repdigit_for_every_digit(self):
        for digit in "0123456789":
            with pytest.raises(InvalidCPFError, match="all identical"):
                validate_cpf(digit * 11)

    def test_rejects_first_check_digit_mismatch(self):
        # Mutate the first check digit (position 9) of the good CPF.
        broken = list(self._GOOD_CPF)
        broken[9] = "0" if broken[9] != "0" else "1"
        with pytest.raises(InvalidCPFError, match="first check digit"):
            validate_cpf("".join(broken))

    def test_rejects_second_check_digit_mismatch(self):
        broken = list(self._GOOD_CPF)
        broken[10] = "0" if broken[10] != "0" else "1"
        with pytest.raises(InvalidCPFError, match="second check digit"):
            validate_cpf("".join(broken))

    def test_rejects_non_string(self):
        with pytest.raises(InvalidCPFError, match="must be a string"):
            validate_cpf(12345678900)  # type: ignore[arg-type]

    def test_accepts_only_digits_no_punctuation(self):
        # Verify the strip pass works for mixed input (parens, spaces).
        assert validate_cpf("(111) 444 777-35") == self._GOOD_CPF


@pytest.mark.unit
class TestValidateInquiryNumber:
    # Canonical PCDF format (#376): four-digit sequence / four-digit year.
    _GOOD = "1234/2026"
    # Legacy CNJ-like format, still accepted for backward compatibility.
    _GOOD_LEGACY = "0001-2026.0001.12345.0001"

    def test_valid_inquiry_number_returns_unchanged(self):
        assert validate_inquiry_number(self._GOOD) == self._GOOD

    def test_accepts_legacy_long_format(self):
        assert validate_inquiry_number(self._GOOD_LEGACY) == self._GOOD_LEGACY

    def test_rejects_two_digit_year(self):
        with pytest.raises(InvalidInquiryNumberError):
            validate_inquiry_number("1234/26")

    def test_rejects_wrong_sequence_length(self):
        with pytest.raises(InvalidInquiryNumberError):
            validate_inquiry_number("123/2026")

    def test_rejects_missing_segments(self):
        with pytest.raises(InvalidInquiryNumberError):
            validate_inquiry_number("0001-2026.0001.12345")

    def test_rejects_wrong_separators(self):
        with pytest.raises(InvalidInquiryNumberError):
            validate_inquiry_number("0001/2026/0001/12345/0001")

    def test_rejects_letters(self):
        with pytest.raises(InvalidInquiryNumberError):
            validate_inquiry_number("ABCD-2026.0001.12345.0001")

    def test_rejects_extra_whitespace(self):
        with pytest.raises(InvalidInquiryNumberError):
            validate_inquiry_number(" 0001-2026.0001.12345.0001 ")

    def test_rejects_non_string(self):
        with pytest.raises(InvalidInquiryNumberError, match="must be a string"):
            validate_inquiry_number(12345)  # type: ignore[arg-type]
