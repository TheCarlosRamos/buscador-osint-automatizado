/**
 * Inquiry-number validator — mirrors :mod:`backend.src.orchestration.validators`.
 *
 * PCDF police inquiries are referenced as ``NNNN/AAAA`` (#376) — a
 * four-digit sequence, a slash, a four-digit year (e.g. ``1234/2026``).
 * The legacy ``XXXX-YYYY.ZZZZ.WWWWW.UUUU`` (CNJ-like) shape is still
 * accepted for backward compatibility. Any deviation 422s server-side;
 * we mirror the regex client-side so the form refuses to submit instead
 * of waiting for a round-trip.
 */

const INQUIRY_NUMBER_RE = /^(?:\d{4}\/\d{4}|\d{4}-\d{4}\.\d{4}\.\d{5}\.\d{4})$/;

export function isValidInquiryNumber(value: string): boolean {
  return INQUIRY_NUMBER_RE.test(value.trim());
}
