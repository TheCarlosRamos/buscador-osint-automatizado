import { describe, expect, it } from 'vitest';

import { isValidInquiryNumber } from './inquiryNumber';

describe('isValidInquiryNumber', () => {
  it('accepts the canonical PCDF format NNNN/AAAA', () => {
    expect(isValidInquiryNumber('1234/2026')).toBe(true);
  });

  it('accepts the legacy long format for backward compatibility', () => {
    expect(isValidInquiryNumber('0001-2026.0001.12345.0001')).toBe(true);
  });

  it('rejects a two-digit year', () => {
    expect(isValidInquiryNumber('1234/26')).toBe(false);
  });

  it('rejects a wrong sequence length', () => {
    expect(isValidInquiryNumber('123/2026')).toBe(false);
    expect(isValidInquiryNumber('12345/2026')).toBe(false);
  });

  it('rejects missing or wrong separators', () => {
    expect(isValidInquiryNumber('12342026')).toBe(false);
    expect(isValidInquiryNumber('1234-2026')).toBe(false);
    expect(isValidInquiryNumber('0001202600011234500001')).toBe(false);
  });

  it('trims surrounding whitespace before matching', () => {
    expect(isValidInquiryNumber('  1234/2026 ')).toBe(true);
  });

  it('rejects empty input', () => {
    expect(isValidInquiryNumber('')).toBe(false);
  });
});
