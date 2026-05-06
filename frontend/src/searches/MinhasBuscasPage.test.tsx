/**
 * Issue #176 — MinhasBuscasPage component coverage.
 *
 * Same coverage shape as ``DossiersListPage.test.tsx``: render the rows the
 * API returns, dispatch the correct query when filters apply, render empty
 * states, surface error alerts, and prove the deep-link to ``/dossiers/{id}``
 * appears only when ``dossierId`` is set.
 */

import userEvent from '@testing-library/user-event';
import { render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type {
  SearchListItem,
  SearchListQuery,
  SearchListResponse,
} from '../api/types';
import { MinhasBuscasPage } from './MinhasBuscasPage';

vi.mock('../api/searches', () => ({
  listSearches: vi.fn(),
}));

vi.mock('../auth/use-inactivity-timeout', () => ({
  useInactivityTimeout: () => undefined,
}));

import { listSearches } from '../api/searches';

function makeItem(overrides: Partial<SearchListItem> = {}): SearchListItem {
  return {
    id: 1,
    createdAt: '2026-04-28T12:00:00Z',
    inquiryNumber: 'PCDF/2026/INQ-1200',
    searchTerms: ['111.444.777-35'],
    status: 'completed',
    createdByAgentName: 'Investigador Mock',
    dossierId: null,
    ...overrides,
  };
}

function makeResponse(
  items: SearchListItem[],
  overrides: Partial<SearchListResponse> = {},
): SearchListResponse {
  return {
    items,
    total: items.length,
    page: 1,
    pageSize: 20,
    ...overrides,
  };
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/searches']}>
      <Routes>
        <Route path="/searches" element={<MinhasBuscasPage />} />
        <Route path="/dossiers/:id" element={<div>Dossier detail stub</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('MinhasBuscasPage', () => {
  beforeEach(() => {
    vi.mocked(listSearches).mockReset();
  });

  it('renders rows returned by listSearches', async () => {
    vi.mocked(listSearches).mockResolvedValueOnce(
      makeResponse([
        makeItem({ id: 1, inquiryNumber: 'PCDF/2026/INQ-1200' }),
        makeItem({
          id: 2,
          inquiryNumber: 'PCDF/2026/INQ-1201',
          status: 'dispatched',
          createdByAgentName: 'Supervisor Mock',
        }),
      ]),
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('PCDF/2026/INQ-1200')).toBeInTheDocument();
    });
    expect(screen.getByText('PCDF/2026/INQ-1201')).toBeInTheDocument();
    expect(screen.getByText('Supervisor Mock')).toBeInTheDocument();
    const table = screen.getByRole('table');
    expect(within(table).getByText('Concluída')).toBeInTheDocument();
    expect(within(table).getByText('Despachada')).toBeInTheDocument();
  });

  it('renders the dossier deep-link only when dossierId is set', async () => {
    vi.mocked(listSearches).mockResolvedValueOnce(
      makeResponse([
        makeItem({ id: 1, dossierId: 4001 }),
        makeItem({ id: 2, dossierId: null }),
      ]),
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByRole('link', { name: 'Ver dossiê' })).toHaveAttribute(
        'href',
        '/dossiers/4001',
      );
    });
    // Only one row carries the link — the other shows a placeholder dash.
    expect(screen.getAllByRole('link', { name: 'Ver dossiê' })).toHaveLength(1);
  });

  it('dispatches the correct query when filters are applied', async () => {
    vi.mocked(listSearches).mockResolvedValue(makeResponse([]));

    renderPage();

    await waitFor(() => expect(listSearches).toHaveBeenCalledTimes(1));

    await userEvent.type(
      screen.getByLabelText('Número do inquérito'),
      'INQ-1200',
    );
    await userEvent.selectOptions(screen.getByLabelText('Status'), 'completed');
    await userEvent.click(
      screen.getByRole('button', { name: 'Aplicar filtros' }),
    );

    await waitFor(() => expect(listSearches).toHaveBeenCalledTimes(2));
    const lastCall = vi.mocked(listSearches).mock
      .calls[1]![0] as SearchListQuery;
    expect(lastCall.page).toBe(1);
    expect(lastCall.pageSize).toBe(20);
    expect(lastCall.inquiryNumber).toBe('INQ-1200');
    expect(lastCall.status).toBe('completed');
  });

  it('clears filters and resets the query', async () => {
    vi.mocked(listSearches).mockResolvedValue(makeResponse([]));

    renderPage();
    await waitFor(() => expect(listSearches).toHaveBeenCalledTimes(1));

    await userEvent.type(
      screen.getByLabelText('Número do inquérito'),
      'INQ-1200',
    );
    await userEvent.click(
      screen.getByRole('button', { name: 'Aplicar filtros' }),
    );
    await waitFor(() => expect(listSearches).toHaveBeenCalledTimes(2));

    await userEvent.click(
      screen.getByRole('button', { name: 'Limpar filtros' }),
    );

    await waitFor(() => expect(listSearches).toHaveBeenCalledTimes(3));
    const cleared = vi.mocked(listSearches).mock
      .calls[2]![0] as SearchListQuery;
    expect(cleared.inquiryNumber).toBeUndefined();
    expect(
      (screen.getByLabelText('Número do inquérito') as HTMLInputElement).value,
    ).toBe('');
  });

  it('renders the empty-catalog state when no rows + no filters', async () => {
    vi.mocked(listSearches).mockResolvedValueOnce(makeResponse([]));

    renderPage();

    await waitFor(() => {
      expect(
        screen.getByText('Você ainda não tem buscas'),
      ).toBeInTheDocument();
    });
  });

  it('switches to "filtered with no results" when a filter is active', async () => {
    vi.mocked(listSearches).mockResolvedValueOnce(makeResponse([]));
    renderPage();
    await waitFor(() => expect(listSearches).toHaveBeenCalledTimes(1));

    vi.mocked(listSearches).mockResolvedValueOnce(makeResponse([]));
    await userEvent.type(
      screen.getByLabelText('Número do inquérito'),
      'NOMATCH',
    );
    await userEvent.click(
      screen.getByRole('button', { name: 'Aplicar filtros' }),
    );

    await waitFor(() =>
      expect(
        screen.getByText('Nenhum resultado para os filtros'),
      ).toBeInTheDocument(),
    );
  });

  it('shows the error alert when listSearches rejects', async () => {
    vi.mocked(listSearches).mockRejectedValueOnce(new Error('boom'));

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Erro ao carregar')).toBeInTheDocument();
    });
    expect(
      screen.getByText(/Não foi possível carregar suas buscas/),
    ).toBeInTheDocument();
  });

  it('disables pagination buttons at the boundaries', async () => {
    const rows = Array.from({ length: 20 }, (_, i) =>
      makeItem({ id: i + 1, inquiryNumber: `INQ-${1200 + i}` }),
    );
    vi.mocked(listSearches).mockResolvedValueOnce(
      makeResponse(rows, { total: 25, page: 1 }),
    );

    renderPage();
    await waitFor(() =>
      expect(screen.getByText('INQ-1200')).toBeInTheDocument(),
    );

    const prev = screen.getByRole('button', { name: 'Anterior' });
    const next = screen.getByRole('button', { name: 'Próxima' });
    expect(prev).toBeDisabled();
    expect(next).not.toBeDisabled();

    vi.mocked(listSearches).mockResolvedValueOnce(
      makeResponse([makeItem({ id: 21, inquiryNumber: 'INQ-1220' })], {
        total: 25,
        page: 2,
      }),
    );
    await userEvent.click(next);
    await waitFor(() =>
      expect(screen.getByText('INQ-1220')).toBeInTheDocument(),
    );

    expect(
      screen.getByRole('button', { name: 'Anterior' }),
    ).not.toBeDisabled();
    expect(screen.getByRole('button', { name: 'Próxima' })).toBeDisabled();
  });
});
