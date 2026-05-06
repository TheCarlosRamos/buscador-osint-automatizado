import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ResultsSummary } from './ResultsSummary';

describe('ResultsSummary', () => {
  it('lists per-source counts and a total', () => {
    render(
      <ResultsSummary
        data={{
          searchId: 1,
          status: 'partial',
          sources: [
            { name: 'DODF', resultCount: 12, status: 'success' },
            { name: 'Receita', resultCount: 3, status: 'success' },
            { name: 'TJDFT', resultCount: 0, status: 'failed' },
          ],
          totalResults: 15,
          persons: [],
          raw: {},
        }}
      />,
    );
    expect(screen.getByText('DODF')).toBeInTheDocument();
    expect(screen.getByText(/TJDFT \(falhou\)/i)).toBeInTheDocument();
    expect(screen.getByText('15')).toBeInTheDocument();
  });

  it('renders empty-state copy when no sources responded', () => {
    render(
      <ResultsSummary
        data={{
          searchId: 1,
          status: 'failed',
          sources: [],
          totalResults: 0,
          persons: [],
          raw: {},
        }}
      />,
    );
    expect(
      screen.getByText(/Nenhuma fonte respondeu/i),
    ).toBeInTheDocument();
  });
});
