import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import type { PersonResult } from '../../api/types';
import { PersonResultsList } from './PersonResultsList';

function makePerson(overrides: Partial<PersonResult> = {}): PersonResult {
  return {
    id: 1,
    fullName: 'João da Silva',
    firstName: 'João',
    surname: 'Silva',
    aliases: [],
    phones: [],
    emails: [],
    addresses: [],
    confidenceScore: 0.5,
    sources: [],
    createdAt: '2026-04-28T14:30:00Z',
    ...overrides,
  };
}

describe('PersonResultsList', () => {
  it('renders one card per person with the correct confidence badge', () => {
    render(
      <PersonResultsList
        persons={[
          makePerson({ id: 1, fullName: 'João', confidenceScore: 0.94 }),
          makePerson({ id: 2, fullName: 'Maria', confidenceScore: 0.62 }),
          makePerson({ id: 3, fullName: 'Anônimo', confidenceScore: 0.18 }),
        ]}
      />,
    );
    expect(screen.getByText('João')).toBeInTheDocument();
    expect(screen.getByText('Maria')).toBeInTheDocument();
    expect(screen.getByText('Anônimo')).toBeInTheDocument();
    // Each badge renders the score with two decimal places.
    expect(screen.getByText('0.94')).toBeInTheDocument();
    expect(screen.getByText('0.62')).toBeInTheDocument();
    expect(screen.getByText('0.18')).toBeInTheDocument();
  });

  it('default sort is descending by confidence (cards in 0.94 → 0.62 → 0.18 order)', () => {
    const { container } = render(
      <PersonResultsList
        persons={[
          makePerson({ id: 1, fullName: 'Médio', confidenceScore: 0.5 }),
          makePerson({ id: 2, fullName: 'Alto', confidenceScore: 0.95 }),
          makePerson({ id: 3, fullName: 'Baixo', confidenceScore: 0.2 }),
        ]}
      />,
    );
    const names = Array.from(
      container.querySelectorAll('.persons-list__name'),
    ).map((el) => el.textContent);
    expect(names).toEqual(['Alto', 'Médio', 'Baixo']);
  });

  it('flipping the sort select reverses the order without remounting', async () => {
    const user = userEvent.setup();
    const { container } = render(
      <PersonResultsList
        persons={[
          makePerson({ id: 1, fullName: 'Alto', confidenceScore: 0.95 }),
          makePerson({ id: 2, fullName: 'Baixo', confidenceScore: 0.2 }),
        ]}
      />,
    );
    await user.selectOptions(screen.getByLabelText(/Ordenar por/i), 'asc');
    const names = Array.from(
      container.querySelectorAll('.persons-list__name'),
    ).map((el) => el.textContent);
    expect(names).toEqual(['Baixo', 'Alto']);
  });

  it('min-confidence slider filters below-threshold persons', () => {
    render(
      <PersonResultsList
        persons={[
          makePerson({ id: 1, fullName: 'Alto', confidenceScore: 0.95 }),
          makePerson({ id: 2, fullName: 'Médio', confidenceScore: 0.55 }),
          makePerson({ id: 3, fullName: 'Baixo', confidenceScore: 0.2 }),
        ]}
      />,
    );
    const slider = screen.getByLabelText(/Confiança mínima/i);
    // userEvent doesn't simulate range drag in jsdom; fireEvent.change is
    // the canonical path for type=range in React Testing Library.
    fireEvent.change(slider, { target: { value: '0.6' } });

    // The "X de N" header should reflect the filter.
    expect(
      screen.getByRole('heading', { name: /Entidades extraídas \(1 de 3\)/i }),
    ).toBeInTheDocument();
    expect(screen.getByText('Alto')).toBeInTheDocument();
    expect(screen.queryByText('Médio')).not.toBeInTheDocument();
    expect(screen.queryByText('Baixo')).not.toBeInTheDocument();
  });

  it('renders the empty-because-filters fallback when no person clears the threshold', () => {
    render(
      <PersonResultsList
        persons={[
          makePerson({ id: 1, fullName: 'Baixo', confidenceScore: 0.2 }),
        ]}
        minConfidence={0.5}
      />,
    );
    expect(
      screen.getByText(/Nenhuma entidade acima de 0\.50 de confiança/i),
    ).toBeInTheDocument();
  });

  it('renders the empty-catalog fallback when persons array is empty', () => {
    render(<PersonResultsList persons={[]} />);
    expect(
      screen.getByText(/Nenhuma entidade foi extraída para esta busca/i),
    ).toBeInTheDocument();
  });

  it('honours controlled props when the parent owns minConfidence + sortDir', async () => {
    const user = userEvent.setup();
    const captured: { min?: number; sort?: 'asc' | 'desc' } = {};
    render(
      <PersonResultsList
        persons={[
          makePerson({ id: 1, fullName: 'Alto', confidenceScore: 0.95 }),
          makePerson({ id: 2, fullName: 'Baixo', confidenceScore: 0.2 }),
        ]}
        minConfidence={0}
        onMinConfidenceChange={(v) => {
          captured.min = v;
        }}
        sortDir="desc"
        onSortDirChange={(v) => {
          captured.sort = v;
        }}
      />,
    );
    await user.selectOptions(screen.getByLabelText(/Ordenar por/i), 'asc');
    expect(captured.sort).toBe('asc');
  });

  it('renders aliases / emails / phones / addresses lines only when present', () => {
    render(
      <PersonResultsList
        persons={[
          makePerson({
            id: 1,
            fullName: 'Joana',
            aliases: ['Jo', 'JS'],
            emails: ['j@x.com'],
            phones: ['(61) 99999-0000'],
            addresses: ['Rua A, 1'],
            confidenceScore: 0.88,
          }),
          makePerson({ id: 2, fullName: 'Anônimo', confidenceScore: 0.5 }),
        ]}
      />,
    );
    // Card doesn't carry an implicit ARIA role — query by closest container.
    const joana = screen.getByText('Joana').closest('.persons-list__card');
    expect(joana).not.toBeNull();
    expect(within(joana as HTMLElement).getByText(/aliases:/i)).toBeInTheDocument();
    expect(within(joana as HTMLElement).getByText(/j@x.com/)).toBeInTheDocument();
    expect(within(joana as HTMLElement).getByText(/99999-0000/)).toBeInTheDocument();
    expect(within(joana as HTMLElement).getByText(/Rua A, 1/)).toBeInTheDocument();

    // Anônimo's card is bare — no contact lines.
    const anon = screen.getByText('Anônimo').closest('.persons-list__card');
    expect(anon).not.toBeNull();
    expect(
      within(anon as HTMLElement).queryByText(/aliases:/i),
    ).not.toBeInTheDocument();
  });

  it('renders the "Fontes" line when sources are present and skips it otherwise (#221)', () => {
    render(
      <PersonResultsList
        persons={[
          makePerson({
            id: 1,
            fullName: 'Comprovado',
            sources: ['dodf', 'jusbrasil'],
            confidenceScore: 0.94,
          }),
          makePerson({
            id: 2,
            fullName: 'SemFontes',
            sources: [],
            confidenceScore: 0.5,
          }),
        ]}
      />,
    );
    const proven = screen.getByText('Comprovado').closest('.persons-list__card');
    expect(proven).not.toBeNull();
    const fontesLine = within(proven as HTMLElement).getByText(/Fontes:/i);
    expect(fontesLine).toBeInTheDocument();
    // ``join(', ')`` keeps the names readable in the same card line.
    expect(fontesLine.parentElement).toHaveTextContent('dodf, jusbrasil');

    // Empty source list must NOT render a malformed "Fontes:" line.
    const empty = screen.getByText('SemFontes').closest('.persons-list__card');
    expect(empty).not.toBeNull();
    expect(
      within(empty as HTMLElement).queryByText(/Fontes:/i),
    ).not.toBeInTheDocument();
  });
});
