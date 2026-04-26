import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';

import { Input } from './Input';

describe('Input', () => {
  it('renders a native input with default class', () => {
    render(<Input aria-label="email" />);
    const input = screen.getByLabelText('email');
    expect(input).toHaveClass('ds-input');
  });

  it('applies the mono variant class', () => {
    render(<Input aria-label="cpf" mono />);
    expect(screen.getByLabelText('cpf')).toHaveClass('ds-input--mono');
  });

  it('marks the input invalid via aria-invalid + class', () => {
    render(<Input aria-label="email" invalid />);
    const input = screen.getByLabelText('email');
    expect(input).toHaveClass('ds-input--invalid');
    expect(input).toHaveAttribute('aria-invalid', 'true');
  });
});
