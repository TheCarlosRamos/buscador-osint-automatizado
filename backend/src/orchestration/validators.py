"""Input validators for the orchestrator's ``POST /api/searches`` body.

Two kinds of input arrive from clients that we have to lock down at the
service boundary so a bad payload never reaches Celery dispatch (or
worse, the audit log):

- **CPF** — the Brazilian individual-taxpayer registry number. Eleven
  digits with a two-digit check-sum at the end. We strip formatting and
  run the check-digit algorithm so a typo or a fabricated number fails
  fast.
- **Inquiry number** — the legal-system case identifier. Format pinned
  by ``MODELAGEM_BANCO_DADOS.md`` and the existing PCDF tooling.

Validators raise the issue-specific :class:`ValueError` subclasses so
the API layer can return a precise error code rather than a generic
422 with no field-level detail.
"""

from __future__ import annotations

import re


class InvalidCPFError(ValueError):
    """Raised when a CPF fails length, all-same-digit, or check-digit
    validation."""


class InvalidInquiryNumberError(ValueError):
    """Raised when the inquiry number doesn't match the canonical
    ``NNNN/AAAA`` shape (nor the legacy ``XXXX-YYYY.ZZZZ.WWWWW.UUUU``)."""


# PCDF inquiry-number format (#376). The real PCDF identifier is
# ``NNNN/AAAA`` — a four-digit sequence, a slash, a four-digit year
# (e.g. ``1234/2026``). The previous long format mirrored a CNJ process
# number and didn't match how investigators reference inquiries, which
# created friction during real evaluation. We keep accepting the legacy
# ``XXXX-YYYY.ZZZZ.WWWWW.UUUU`` shape so any value already in flight (or
# stored) still validates, but the canonical input is the short form.
_INQUIRY_NUMBER_RE = re.compile(r"^(?:\d{4}/\d{4}|\d{4}-\d{4}\.\d{4}\.\d{5}\.\d{4})$")

# CPFs whose digits are all identical pass the check-digit algorithm
# but are NOT valid (Receita Federal rejects them). Hard-coded so a
# fabricator can't sneak ``111.111.111-11`` through.
_INVALID_CPF_REPDIGIT = frozenset(d * 11 for d in "0123456789")


def validate_cpf(cpf: str) -> str:
    """Strip formatting, validate length + repdigit + check digits.

    Returns the canonical 11-digit form (no dots, no dashes). Raises
    :class:`InvalidCPFError` on any failure with a message that names the
    specific failure mode — the API layer can pass it straight back to
    the client.
    """
    if not isinstance(cpf, str):
        raise InvalidCPFError("cpf must be a string")

    digits = "".join(ch for ch in cpf if ch.isdigit())
    if len(digits) != 11:
        raise InvalidCPFError(f"cpf must have 11 digits after stripping formatting, got {len(digits)}")

    if digits in _INVALID_CPF_REPDIGIT:
        raise InvalidCPFError("cpf with all identical digits is not valid")

    # First check digit: sum of digits[0..9] times weights 10..2, modulo
    # 11; if the remainder is 0 or 1 the digit is 0, else 11 - remainder.
    first_check = _compute_cpf_check_digit(digits[:9], start_weight=10)
    if int(digits[9]) != first_check:
        raise InvalidCPFError("cpf first check digit mismatch")

    second_check = _compute_cpf_check_digit(digits[:10], start_weight=11)
    if int(digits[10]) != second_check:
        raise InvalidCPFError("cpf second check digit mismatch")

    return digits


def _compute_cpf_check_digit(digits: str, *, start_weight: int) -> int:
    total = sum(int(d) * (start_weight - i) for i, d in enumerate(digits))
    remainder = total % 11
    return 0 if remainder < 2 else 11 - remainder


def validate_inquiry_number(inquiry_number: str) -> str:
    """Validate the inquiry number against the canonical PCDF format.

    Returns the value unchanged (already normalised). Raises
    :class:`InvalidInquiryNumberError` on mismatch.
    """
    if not isinstance(inquiry_number, str):
        raise InvalidInquiryNumberError("inquiry_number must be a string")
    if not _INQUIRY_NUMBER_RE.match(inquiry_number):
        raise InvalidInquiryNumberError(
            "inquiry_number must match NNNN/AAAA (e.g. '1234/2026')"
        )
    return inquiry_number
