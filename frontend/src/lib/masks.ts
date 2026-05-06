/**
 * Brazilian phone-number mask. Backend accepts any non-empty value as a
 * ``criterion_type='phone'`` so the mask is purely a UX aid.
 *
 * Format: ``(00) 00000-0000`` for mobiles (11 digits) /
 * ``(00) 0000-0000`` for landlines (10 digits). The mask formats
 * progressively as digits arrive so the cursor never jumps unexpectedly.
 */

const MOBILE_DIGITS = 11;
const LANDLINE_DIGITS = 10;

export function stripPhoneFormatting(value: string): string {
  return value.replace(/\D/g, '');
}

export function formatPhoneMask(value: string): string {
  const digits = stripPhoneFormatting(value).slice(0, MOBILE_DIGITS);
  if (digits.length === 0) {
    return '';
  }
  if (digits.length <= 2) {
    return `(${digits}`;
  }
  if (digits.length <= 6) {
    return `(${digits.slice(0, 2)}) ${digits.slice(2)}`;
  }
  if (digits.length <= LANDLINE_DIGITS) {
    return `(${digits.slice(0, 2)}) ${digits.slice(2, 6)}-${digits.slice(6)}`;
  }
  return `(${digits.slice(0, 2)}) ${digits.slice(2, 7)}-${digits.slice(7)}`;
}
