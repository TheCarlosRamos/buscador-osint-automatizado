/**
 * Brazilian CPF helpers — issues #14 / #63 / #64.
 *
 * The CPF check digits use a position-weighted modulo-11 (NOT Luhn —
 * the issue copy says "Luhn-equivalent" but Receita Federal's algorithm
 * is its own). Repdigit CPFs ("111.111.111-11" etc.) pass the check
 * digits but are rejected explicitly because the SERPRO never issues
 * them. The frontend mirrors :mod:`backend.src.orchestration.validators`
 * so the user gets the same accept/reject decision client-side without
 * a round-trip.
 */

const CPF_DIGITS = 11;

const REPDIGIT_PATTERN = /^(\d)\1{10}$/;

/** Strip dots and dashes — leaves only digits. */
export function stripCpfFormatting(value: string): string {
  return value.replace(/\D/g, '');
}

/** Format a digits-only CPF as ``000.000.000-00``. Pass-through for partial input. */
export function formatCpfMask(value: string): string {
  const digits = stripCpfFormatting(value).slice(0, CPF_DIGITS);
  if (digits.length <= 3) {
    return digits;
  }
  if (digits.length <= 6) {
    return `${digits.slice(0, 3)}.${digits.slice(3)}`;
  }
  if (digits.length <= 9) {
    return `${digits.slice(0, 3)}.${digits.slice(3, 6)}.${digits.slice(6)}`;
  }
  return `${digits.slice(0, 3)}.${digits.slice(3, 6)}.${digits.slice(6, 9)}-${digits.slice(9)}`;
}

function computeCheckDigit(digits: string, weightStart: number): number {
  let sum = 0;
  for (let i = 0; i < digits.length; i += 1) {
    sum += Number(digits[i]) * (weightStart - i);
  }
  const remainder = sum % CPF_DIGITS;
  return remainder < 2 ? 0 : CPF_DIGITS - remainder;
}

/**
 * Returns true when ``value`` parses to 11 digits and both check digits
 * match. ``value`` may carry the standard mask; whitespace and hyphens
 * are stripped before validation.
 */
export function isValidCpf(value: string): boolean {
  const digits = stripCpfFormatting(value);
  if (digits.length !== CPF_DIGITS) {
    return false;
  }
  if (REPDIGIT_PATTERN.test(digits)) {
    return false;
  }
  const firstCheck = computeCheckDigit(digits.slice(0, 9), 10);
  if (firstCheck !== Number(digits[9])) {
    return false;
  }
  const secondCheck = computeCheckDigit(digits.slice(0, 10), 11);
  return secondCheck === Number(digits[10]);
}
