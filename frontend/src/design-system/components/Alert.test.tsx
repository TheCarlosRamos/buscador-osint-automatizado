import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';

import { Alert } from './Alert';

describe('Alert', () => {
  it.each(['success', 'warning', 'error', 'info'] as const)(
    'applies the %s tone class',
    (tone) => {
      render(
        <Alert tone={tone} title="Aviso">
          conteúdo
        </Alert>,
      );
      const alert = screen.getByRole('alert');
      expect(alert).toHaveClass(`ds-alert--${tone}`);
    },
  );

  it('renders title and body', () => {
    render(
      <Alert tone="info" title="Aviso importante">
        descrição detalhada
      </Alert>,
    );
    expect(screen.getByText('Aviso importante')).toBeInTheDocument();
    expect(screen.getByText('descrição detalhada')).toBeInTheDocument();
  });
});
