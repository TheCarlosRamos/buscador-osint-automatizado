import { describe, expect, it } from 'vitest';

import { isValidInquiryNumber } from './inquiryNumber';

describe('isValidInquiryNumber', () => {
  it('accepts the canonical format', () => {
    expect(isValidInquiryNumber('0001-2026.0001.12345.0001')).toBe(true);
  });

  it('rejects missing separators', () => {
    expect(isValidInquiryNumber('0001202600011234500001')).toBe(false);
    expect(isValidInquiryNumber('0001 2026.0001.12345.0001')).toBe(false);
  });

  it('rejects wrong segment lengths', () => {
    expect(isValidInquiryNumber('001-2026.0001.12345.0001')).toBe(false);
    expect(isValidInquiryNumber('0001-2026.0001.1234.0001')).toBe(false);
  });

  it('trims surrounding whitespace before matching', () => {
    expect(isValidInquiryNumber('  0001-2026.0001.12345.0001 ')).toBe(true);
  });

  it('rejects empty input', () => {
    expect(isValidInquiryNumber('')).toBe(false);
  });
});
