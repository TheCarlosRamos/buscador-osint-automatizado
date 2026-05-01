import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';

import { FormField } from './FormField';
import { Input } from './Input';

describe('FormField', () => {
  it('renders the label associated with the input', () => {
    render(
      <FormField label="E-mail" htmlFor="email">
        <Input id="email" />
      </FormField>,
    );
    expect(screen.getByLabelText('E-mail')).toBeInTheDocument();
  });

  it('renders helper text when no error is set', () => {
    render(
      <FormField
        label="Senha"
        htmlFor="pwd"
        helperText="Mínimo de 8 caracteres"
      >
        <Input id="pwd" type="password" />
      </FormField>,
    );
    expect(screen.getByText('Mínimo de 8 caracteres')).toBeInTheDocument();
  });

  it('renders error text and hides helper when both are set', () => {
    render(
      <FormField
        label="Senha"
        htmlFor="pwd"
        helperText="Mínimo de 8 caracteres"
        error="Campo obrigatório"
      >
        <Input id="pwd" type="password" />
      </FormField>,
    );
    expect(screen.getByText('Campo obrigatório')).toBeInTheDocument();
    expect(screen.queryByText('Mínimo de 8 caracteres')).not.toBeInTheDocument();
  });
});
