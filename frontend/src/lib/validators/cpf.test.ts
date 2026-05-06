import { describe, expect, it } from 'vitest';

import { formatCpfMask, isValidCpf, stripCpfFormatting } from './cpf';

describe('isValidCpf', () => {
  it('accepts well-known valid CPFs', () => {
    // Generated via the Receita Federal's published algorithm; matches
    // backend ``test_orchestration_validators.py``.
    expect(isValidCpf('11144477735')).toBe(true);
    expect(isValidCpf('111.444.777-35')).toBe(true);
  });

  it('rejects the all-same-digit cohort', () => {
    for (let d = 0; d <= 9; d += 1) {
      expect(isValidCpf(String(d).repeat(11))).toBe(false);
    }
  });

  it('rejects bad check digits', () => {
    expect(isValidCpf('11144477736')).toBe(false);
    expect(isValidCpf('111.444.777-30')).toBe(false);
  });

  it('rejects strings with the wrong digit count', () => {
    expect(isValidCpf('1114447773')).toBe(false);
    expect(isValidCpf('111444777350')).toBe(false);
    expect(isValidCpf('')).toBe(false);
  });

  it('strips non-digit formatting before validating', () => {
    expect(isValidCpf('  111.444.777-35  ')).toBe(true);
    expect(isValidCpf('111-444-777-35')).toBe(true);
  });
});

describe('formatCpfMask', () => {
  it('formats progressively as digits arrive', () => {
    expect(formatCpfMask('1')).toBe('1');
    expect(formatCpfMask('111')).toBe('111');
    expect(formatCpfMask('1114')).toBe('111.4');
    expect(formatCpfMask('111444')).toBe('111.444');
    expect(formatCpfMask('1114447')).toBe('111.444.7');
    expect(formatCpfMask('111444777')).toBe('111.444.777');
    expect(formatCpfMask('11144477735')).toBe('111.444.777-35');
  });

  it('truncates beyond 11 digits', () => {
    expect(formatCpfMask('111444777350000')).toBe('111.444.777-35');
  });

  it('ignores existing mask characters', () => {
    expect(formatCpfMask('111.444.777-35')).toBe('111.444.777-35');
  });
});

describe('stripCpfFormatting', () => {
  it('keeps digits only', () => {
    expect(stripCpfFormatting('111.444.777-35')).toBe('11144477735');
    expect(stripCpfFormatting(' 111 444 777 35 ')).toBe('11144477735');
  });
});
