/**
 * Inquiry-number validator — mirrors :mod:`backend.src.orchestration.validators`.
 *
 * Brazilian police inquiry IDs follow ``XXXX-YYYY.ZZZZ.WWWWW.UUUU`` —
 * four-digit sequence, four-digit year, four-digit court, five-digit
 * unit, four-digit verifier. Any deviation 422s server-side; we mirror
 * the regex client-side so the form refuses to submit instead of waiting
 * for a round-trip.
 */

const INQUIRY_NUMBER_RE = /^\d{4}-\d{4}\.\d{4}\.\d{5}\.\d{4}$/;

export function isValidInquiryNumber(value: string): boolean {
  return INQUIRY_NUMBER_RE.test(value.trim());
}
