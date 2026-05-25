/**
 * Issue #15 — DossiersListPage component coverage.
 *
 * The frontend doesn't enforce RBAC for dossier visibility (the real backend
 * filters server-side and is covered in PRs #65 / #155); these tests assert
 * that the list page **faithfully renders whatever ``listDossiers`` returns**
 * for each role, plus the filter / pagination / error contracts. Visual
 * regression baselines for the same scenarios live in
 * ``frontend/tests-e2e/dossiers-screens.spec.ts``.
 */

import userEvent from '@testing-library/user-event';
import { render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type {
  DossierListItem,
  DossierListQuery,
  DossierListResponse,
} from '../api/types';
import { DossiersListPage } from './DossiersListPage';

vi.mock('../api/dossiers', () => ({
  listDossiers: vi.fn(),
}));

vi.mock('../auth/use-inactivity-timeout', () => ({
  useInactivityTimeout: () => undefined,
}));

import { listDossiers } from '../api/dossiers';

function makeListItem(
  overrides: Partial<DossierListItem> = {},
): DossierListItem {
  return {
    id: '1',
    versionNumber: 1,
    isLatestVersion: true,
    createdAt: '2026-04-28T12:00:00Z',
    inquiryNumber: 'PCDF/2026/INQ-1200',
    searchTerms: ['Acme Ltda', 'CNPJ'],
    status: 'completed',
    createdByAgentName: 'Ana Silva',
    ...overrides,
  };
}

function makeResponse(
  items: DossierListItem[],
  overrides: Partial<DossierListResponse> = {},
): DossierListResponse {
  return {
    items,
    total: items.length,
    page: 1,
    pageSize: 20,
    ...overrides,
  };
}

function renderListPage(initialPath = '/dossiers') {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <Routes>
        <Route path="/dossiers" element={<DossiersListPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('DossiersListPage', () => {
  beforeEach(() => {
    vi.mocked(listDossiers).mockReset();
  });

  it('renders rows returned by listDossiers', async () => {
    vi.mocked(listDossiers).mockResolvedValueOnce(
      makeResponse([
        makeListItem({ id: '1', inquiryNumber: 'PCDF/2026/INQ-1200' }),
        makeListItem({
          id: '2',
          inquiryNumber: 'PCDF/2026/INQ-1201',
          createdByAgentName: 'Bruno Costa',
          status: 'in_progress',
        }),
      ]),
    );

    renderListPage();

    await waitFor(() => {
      expect(screen.getByText('PCDF/2026/INQ-1200')).toBeInTheDocument();
    });
    expect(screen.getByText('PCDF/2026/INQ-1201')).toBeInTheDocument();
    expect(screen.getByText('Bruno Costa')).toBeInTheDocument();
    // "Em andamento" appears in both the status select option and the row
    // badge — assert at least one in the table body specifically.
    const table = screen.getByRole('table');
    expect(within(table).getByText('Em andamento')).toBeInTheDocument();
  });

  it('dispatches the correct query when filters are applied', async () => {
    vi.mocked(listDossiers).mockResolvedValue(makeResponse([]));

    renderListPage();

    // Initial load — wait for the first call to resolve so subsequent calls
    // are unambiguous in the mock history.
    await waitFor(() => expect(listDossiers).toHaveBeenCalledTimes(1));

    const inquiryInput = screen.getByLabelText('Numero do inquerito');
    await userEvent.type(inquiryInput, 'INQ-1200');

    const textInput = screen.getByLabelText(/Busca textual/);
    await userEvent.type(textInput, 'Acme');

    const statusSelect = screen.getByLabelText('Status');
    await userEvent.selectOptions(statusSelect, 'completed');

    await userEvent.click(
      screen.getByRole('button', { name: 'Aplicar filtros' }),
    );

    await waitFor(() => expect(listDossiers).toHaveBeenCalledTimes(2));
    const lastCall = vi.mocked(listDossiers).mock
      .calls[1]![0] as DossierListQuery;
    expect(lastCall.page).toBe(1);
    expect(lastCall.pageSize).toBe(20);
    expect(lastCall.inquiryNumber).toBe('INQ-1200');
    expect(lastCall.textSearch).toBe('Acme');
    expect(lastCall.status).toBe('completed');
  });

  it('clears all filters and resets the query when "Limpar filtros" is clicked', async () => {
    vi.mocked(listDossiers).mockResolvedValue(makeResponse([]));

    renderListPage();
    await waitFor(() => expect(listDossiers).toHaveBeenCalledTimes(1));

    const inquiryInput = screen.getByLabelText('Numero do inquerito');
    await userEvent.type(inquiryInput, 'INQ-1200');
    await userEvent.click(
      screen.getByRole('button', { name: 'Aplicar filtros' }),
    );
    await waitFor(() => expect(listDossiers).toHaveBeenCalledTimes(2));

    await userEvent.click(
      screen.getByRole('button', { name: 'Limpar filtros' }),
    );

    await waitFor(() => expect(listDossiers).toHaveBeenCalledTimes(3));
    const cleared = vi.mocked(listDossiers).mock
      .calls[2]![0] as DossierListQuery;
    expect(cleared.inquiryNumber).toBeUndefined();
    expect(cleared.status).toBe('');
    expect(
      (screen.getByLabelText('Numero do inquerito') as HTMLInputElement).value,
    ).toBe('');
  });

  it('renders the "filtered with no results" empty state', async () => {
    vi.mocked(listDossiers).mockResolvedValueOnce(makeResponse([]));
    // First call returns empty before any filter is applied — looks like an
    // empty catalog. Apply a filter and resolve again with empty to switch
    // to the "no results for these filters" state.
    renderListPage();
    await waitFor(() => expect(listDossiers).toHaveBeenCalledTimes(1));
    expect(screen.getByText('Ainda nao ha dossiês')).toBeInTheDocument();

    vi.mocked(listDossiers).mockResolvedValueOnce(makeResponse([]));
    await userEvent.type(
      screen.getByLabelText('Numero do inquerito'),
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

  it('disables pagination buttons at the boundaries', async () => {
    // 25 rows total -> 2 pages of 20 + 5 remainder.
    const rows = Array.from({ length: 20 }, (_, i) =>
      makeListItem({ id: String(i + 1), inquiryNumber: `INQ-${1200 + i}` }),
    );
    vi.mocked(listDossiers).mockResolvedValueOnce(
      makeResponse(rows, { total: 25, page: 1 }),
    );

    renderListPage();
    await waitFor(() =>
      expect(screen.getByText('INQ-1200')).toBeInTheDocument(),
    );

    const prev = screen.getByRole('button', { name: 'Anterior' });
    const next = screen.getByRole('button', { name: 'Proxima' });
    expect(prev).toBeDisabled();
    expect(next).not.toBeDisabled();

    vi.mocked(listDossiers).mockResolvedValueOnce(
      makeResponse([makeListItem({ id: '21', inquiryNumber: 'INQ-1220' })], {
        total: 25,
        page: 2,
      }),
    );
    await userEvent.click(next);
    await waitFor(() =>
      expect(screen.getByText('INQ-1220')).toBeInTheDocument(),
    );

    expect(screen.getByRole('button', { name: 'Anterior' })).not.toBeDisabled();
    expect(screen.getByRole('button', { name: 'Proxima' })).toBeDisabled();
  });

  it('hydrates form draft and query from URL search params on mount (#186)', async () => {
    vi.mocked(listDossiers).mockResolvedValue(makeResponse([]));

    renderListPage(
      '/dossiers?status=completed&inquiry_number=PCDF/2026/INQ-1200&page=2',
    );

    await waitFor(() => expect(listDossiers).toHaveBeenCalledTimes(1));

    const firstCall = vi.mocked(listDossiers).mock
      .calls[0]![0] as DossierListQuery;
    expect(firstCall.status).toBe('completed');
    expect(firstCall.inquiryNumber).toBe('PCDF/2026/INQ-1200');
    expect(firstCall.page).toBe(2);

    expect(
      (screen.getByLabelText('Numero do inquerito') as HTMLInputElement).value,
    ).toBe('PCDF/2026/INQ-1200');
    expect((screen.getByLabelText('Status') as HTMLSelectElement).value).toBe(
      'completed',
    );
  });

  it('shows the error alert when listDossiers rejects', async () => {
    vi.mocked(listDossiers).mockRejectedValueOnce(new Error('boom'));

    renderListPage();

    await waitFor(() => {
      expect(screen.getByText('Erro ao carregar')).toBeInTheDocument();
    });
    expect(
      screen.getByText(/Nao foi possivel carregar os dossiês/),
    ).toBeInTheDocument();
  });

  describe('role-scope rendering', () => {
    it('faithfully renders the investigator-scoped subset returned by the API', async () => {
      // Investigator only owns rows where mock generatedById === user.id.
      // The component should render exactly that subset — not filter further.
      vi.mocked(listDossiers).mockResolvedValueOnce(
        makeResponse(
          [
            makeListItem({
              id: '2',
              inquiryNumber: 'PCDF/2026/INQ-1201',
              createdByAgentName: 'Investigador Mock',
            }),
            makeListItem({
              id: '5',
              inquiryNumber: 'PCDF/2026/INQ-1204',
              createdByAgentName: 'Investigador Mock',
            }),
          ],
          { total: 2 },
        ),
      );

      renderListPage();

      await waitFor(() =>
        expect(screen.getByText('PCDF/2026/INQ-1201')).toBeInTheDocument(),
      );
      expect(screen.getByText('PCDF/2026/INQ-1204')).toBeInTheDocument();

      const table = screen.getByRole('table');
      const dataRows = within(table).getAllByRole('row').slice(1); // exclude header
      expect(dataRows).toHaveLength(2);
      // Pagination meta line reflects the scoped total — never bigger than
      // what the API said. If the frontend silently re-filtered or padded,
      // this would break.
      expect(screen.getByText(/Mostrando 2 de 2 dossiês/)).toBeInTheDocument();
    });

    it('faithfully renders the supervisor / administrator full catalog', async () => {
      const rows = Array.from({ length: 6 }, (_, i) =>
        makeListItem({
          id: String(i + 1),
          inquiryNumber: `PCDF/2026/INQ-${1200 + i}`,
          createdByAgentName: i % 2 === 0 ? 'Ana Silva' : 'Bruno Costa',
        }),
      );
      vi.mocked(listDossiers).mockResolvedValueOnce(
        makeResponse(rows, { total: 6 }),
      );

      renderListPage();

      await waitFor(() =>
        expect(screen.getByText('PCDF/2026/INQ-1200')).toBeInTheDocument(),
      );
      // Multiple distinct agents render — proof the table doesn't collapse
      // by author. Critical because the SUPERVISOR / ADMINISTRATOR view is
      // defined by *seeing other people's* dossiers.
      expect(screen.getAllByText('Ana Silva').length).toBeGreaterThan(0);
      expect(screen.getAllByText('Bruno Costa').length).toBeGreaterThan(0);
      expect(screen.getByText(/Mostrando 6 de 6 dossiês/)).toBeInTheDocument();
    });
  });
});
