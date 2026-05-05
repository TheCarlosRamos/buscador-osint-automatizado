import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ScraperStatusCard } from './ScraperStatusCard';

describe('ScraperStatusCard', () => {
  it('renders the result count for SUCCESS', () => {
    render(
      <ScraperStatusCard
        name="DODF"
        worker={{ status: 'SUCCESS', resultCount: 12 }}
      />,
    );
    expect(screen.getByText('DODF')).toBeInTheDocument();
    expect(screen.getByText('Sucesso')).toBeInTheDocument();
    expect(screen.getByText('12 resultados')).toBeInTheDocument();
  });

  it('renders the error message for FAILURE', () => {
    render(
      <ScraperStatusCard
        name="TJDFT"
        worker={{ status: 'FAILURE', error: 'timeout' }}
      />,
    );
    expect(screen.getByText('Falha')).toBeInTheDocument();
    expect(screen.getByText(/Erro: timeout/i)).toBeInTheDocument();
  });

  it('omits count and error for PENDING / RUNNING', () => {
    const { rerender } = render(
      <ScraperStatusCard name="Receita" worker={{ status: 'PENDING' }} />,
    );
    expect(screen.queryByText(/resultado/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Erro/i)).not.toBeInTheDocument();

    rerender(
      <ScraperStatusCard name="Receita" worker={{ status: 'RUNNING' }} />,
    );
    expect(screen.getByText('Em execução')).toBeInTheDocument();
    expect(screen.queryByText(/resultado/i)).not.toBeInTheDocument();
  });
});
