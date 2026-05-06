import { describe, expect, it } from 'vitest';

import { formatPhoneMask, stripPhoneFormatting } from './masks';

describe('formatPhoneMask', () => {
  it('formats progressively for mobile numbers', () => {
    expect(formatPhoneMask('')).toBe('');
    expect(formatPhoneMask('6')).toBe('(6');
    expect(formatPhoneMask('61')).toBe('(61');
    expect(formatPhoneMask('619')).toBe('(61) 9');
    expect(formatPhoneMask('619999')).toBe('(61) 9999');
    expect(formatPhoneMask('61999991')).toBe('(61) 9999-91');
    expect(formatPhoneMask('61999990000')).toBe('(61) 99999-0000');
  });

  it('falls back to landline mask for 10-digit input', () => {
    expect(formatPhoneMask('6133334444')).toBe('(61) 3333-4444');
  });

  it('truncates beyond 11 digits', () => {
    expect(formatPhoneMask('619999900001234')).toBe('(61) 99999-0000');
  });
});

describe('stripPhoneFormatting', () => {
  it('keeps digits only', () => {
    expect(stripPhoneFormatting('(61) 99999-0000')).toBe('61999990000');
    expect(stripPhoneFormatting('+55 (61) 99999-0000')).toBe('5561999990000');
  });
});
