/**
 * Issue #216 — InqueritosListPage component coverage.
 *
 * Mirrors the shape of ``MinhasBuscasPage.test.tsx``: render the rows
 * the API returns, dispatch the correct query when filters apply,
 * render empty states, surface error alerts, and prove the
 * ``Ver buscas`` deep-link points at the expected ``/searches`` query.
 */

import userEvent from '@testing-library/user-event';
import { render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type {
  InquiryListItem,
  InquiryListQuery,
  InquiryListResponse,
} from '../api/types';
import { InqueritosListPage } from './InqueritosListPage';

vi.mock('../api/inquiries', () => ({
  listInquiries: vi.fn(),
}));

import { listInquiries } from '../api/inquiries';

function makeItem(overrides: Partial<InquiryListItem> = {}): InquiryListItem {
  return {
    id: 5001,
    code: '0001-2026.0001.12345.0001',
    status: 'open',
    createdAt: '2026-04-28T14:30:00Z',
    responsibleAgentName: 'Investigador Mock',
    deadline: null,
    classification: null,
    linkedSearchCount: 1,
    ...overrides,
  };
}

function makeResponse(
  items: InquiryListItem[],
  overrides: Partial<InquiryListResponse> = {},
): InquiryListResponse {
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
    <MemoryRouter initialEntries={['/inquiries']}>
      <Routes>
        <Route path="/inquiries" element={<InqueritosListPage />} />
        <Route path="/searches" element={<div>Searches list stub</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('InqueritosListPage', () => {
  beforeEach(() => {
    vi.mocked(listInquiries).mockReset();
  });

  it('renders rows returned by listInquiries with the right badges', async () => {
    vi.mocked(listInquiries).mockResolvedValueOnce(
      makeResponse([
        makeItem({ id: 1, code: 'ALPHA-2026.0001.00001.0001' }),
        makeItem({
          id: 2,
          code: 'BRAVO-2026.0001.00002.0001',
          status: 'closed',
          responsibleAgentName: null,
        }),
      ]),
    );

    renderPage();

    await waitFor(() => {
      expect(
        screen.getByText('ALPHA-2026.0001.00001.0001'),
      ).toBeInTheDocument();
    });
    expect(screen.getByText('BRAVO-2026.0001.00002.0001')).toBeInTheDocument();
    const table = screen.getByRole('table');
    expect(within(table).getByText('Aberto')).toBeInTheDocument();
    expect(within(table).getByText('Fechado')).toBeInTheDocument();
    // Implicitly-created inquiry (no responsible agent) renders a dash.
    expect(within(table).getAllByText('—').length).toBeGreaterThan(0);
  });

  it('points each row at the searches list filtered by inquiry code', async () => {
    vi.mocked(listInquiries).mockResolvedValueOnce(
      makeResponse([makeItem({ id: 1, code: '0001-2026.0001.12345.0001' })]),
    );

    renderPage();

    const link = await screen.findByRole('link', { name: 'Ver buscas' });
    expect(link).toHaveAttribute(
      'href',
      '/searches?inquiry_number=0001-2026.0001.12345.0001',
    );
  });

  it('dispatches the correct query when filters are applied', async () => {
    vi.mocked(listInquiries).mockResolvedValue(makeResponse([]));

    renderPage();

    await waitFor(() => expect(listInquiries).toHaveBeenCalledTimes(1));

    await userEvent.type(
      screen.getByLabelText('Número do inquérito'),
      'ALPHA',
    );
    await userEvent.selectOptions(screen.getByLabelText('Status'), 'open');
    await userEvent.click(
      screen.getByRole('button', { name: 'Aplicar filtros' }),
    );

    await waitFor(() => expect(listInquiries).toHaveBeenCalledTimes(2));
    const lastCall = vi.mocked(listInquiries).mock.calls[1]![0] as InquiryListQuery;
    expect(lastCall.page).toBe(1);
    expect(lastCall.pageSize).toBe(20);
    expect(lastCall.code).toBe('ALPHA');
    expect(lastCall.status).toBe('open');
  });

  it('renders the empty-catalog state when no rows + no filters', async () => {
    vi.mocked(listInquiries).mockResolvedValueOnce(makeResponse([]));
    renderPage();
    expect(
      await screen.findByText('Você ainda não tem inquéritos'),
    ).toBeInTheDocument();
  });

  it('renders the empty-because-filters state when filters cleared no rows', async () => {
    vi.mocked(listInquiries).mockResolvedValue(makeResponse([]));
    renderPage();
    await waitFor(() => expect(listInquiries).toHaveBeenCalledTimes(1));

    await userEvent.type(
      screen.getByLabelText('Número do inquérito'),
      'NO-MATCH',
    );
    await userEvent.click(
      screen.getByRole('button', { name: 'Aplicar filtros' }),
    );

    expect(
      await screen.findByText('Nenhum resultado para os filtros'),
    ).toBeInTheDocument();
  });

  it('surfaces an error alert when listInquiries rejects', async () => {
    vi.mocked(listInquiries).mockRejectedValueOnce(new Error('boom'));
    renderPage();
    expect(
      await screen.findByText(/Não foi possível carregar os inquéritos/i),
    ).toBeInTheDocument();
  });

  it('clears filters and resets the query', async () => {
    vi.mocked(listInquiries).mockResolvedValue(makeResponse([]));
    renderPage();
    await waitFor(() => expect(listInquiries).toHaveBeenCalledTimes(1));

    await userEvent.type(
      screen.getByLabelText('Número do inquérito'),
      'ALPHA',
    );
    await userEvent.click(
      screen.getByRole('button', { name: 'Aplicar filtros' }),
    );
    await waitFor(() => expect(listInquiries).toHaveBeenCalledTimes(2));

    await userEvent.click(
      screen.getByRole('button', { name: 'Limpar filtros' }),
    );
    await waitFor(() => expect(listInquiries).toHaveBeenCalledTimes(3));
    const cleared = vi.mocked(listInquiries).mock.calls[2]![0] as InquiryListQuery;
    expect(cleared.code).toBeUndefined();
    expect(
      (screen.getByLabelText('Número do inquérito') as HTMLInputElement).value,
    ).toBe('');
  });
});
