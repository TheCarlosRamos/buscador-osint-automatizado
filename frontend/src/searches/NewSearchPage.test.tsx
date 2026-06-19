import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../api/searches', () => ({
  createSearch: vi.fn(),
}));

import { createSearch } from '../api/searches';
import { ApiError } from '../api/errors';
import { NewSearchPage } from './NewSearchPage';

const VALID_INQUIRY = '1234/2026';

function apiError(status: number, detail: unknown): ApiError {
  return new ApiError({
    message: String(status),
    status,
    code: `HTTP_${status}`,
    endpoint: '/searches',
    method: 'POST',
    retryable: status >= 500,
    details: detail === undefined ? null : { detail },
  });
}

async function submitValidSearch() {
  const user = userEvent.setup();
  renderPage();
  await user.type(screen.getByLabelText(/Número do inquérito/i), VALID_INQUIRY);
  await user.type(screen.getByLabelText(/Nome completo/i), 'Joana');
  await user.click(screen.getByRole('button', { name: /Iniciar busca/i }));
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/searches/new']}>
      <Routes>
        <Route path="/searches/new" element={<NewSearchPage />} />
        <Route
          path="/searches/:searchId"
          element={<div data-testid="progress-page">progress</div>}
        />
        <Route path="/searches" element={<div data-testid="list-page">list</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('NewSearchPage', () => {
  it('navigates to /searches/:id on accepted submission', async () => {
    const user = userEvent.setup();
    vi.mocked(createSearch).mockResolvedValueOnce({
      searchId: 4271,
      statusUrl: '/api/searches/4271/status',
      streamUrl: '/api/events/stream?search_id=4271',
      inFlight: 1,
    });
    renderPage();

    await user.type(
      screen.getByLabelText(/Número do inquérito/i),
      VALID_INQUIRY,
    );
    await user.type(screen.getByLabelText(/Nome completo/i), 'Joana');
    await user.click(screen.getByRole('button', { name: /Iniciar busca/i }));

    await waitFor(() => {
      expect(screen.getByTestId('progress-page')).toBeInTheDocument();
    });
    expect(createSearch).toHaveBeenCalledWith({
      inquiryNumber: VALID_INQUIRY,
      criterios: [{ criterionType: 'name', criterionValue: 'Joana' }],
    });
  });

  it('renders a generic message on a 422 with no recognizable code', async () => {
    vi.mocked(createSearch).mockRejectedValueOnce(apiError(422, undefined));
    await submitValidSearch();
    expect(
      await screen.findByText(/Algum campo é inválido/i),
    ).toBeInTheDocument();
  });

  it('maps invalid_inquiry_number to a format-specific message (#374)', async () => {
    vi.mocked(createSearch).mockRejectedValueOnce(
      apiError(422, 'invalid_inquiry_number'),
    );
    await submitValidSearch();
    expect(
      await screen.findByText(/Número do inquérito inválido.*NNNN\/AAAA/i),
    ).toBeInTheDocument();
  });

  it('maps invalid_cpf to a CPF-specific message (#374)', async () => {
    vi.mocked(createSearch).mockRejectedValueOnce(apiError(422, 'invalid_cpf'));
    await submitValidSearch();
    expect(await screen.findByText(/CPF inválido/i)).toBeInTheDocument();
  });

  it('maps the Pydantic at_least_one_search_term_required code (#374)', async () => {
    vi.mocked(createSearch).mockRejectedValueOnce(
      apiError(422, [
        { type: 'value_error', msg: 'Value error, at_least_one_search_term_required' },
      ]),
    );
    await submitValidSearch();
    expect(
      await screen.findByText(/ao menos um CPF ou critério/i),
    ).toBeInTheDocument();
  });

  it('maps rate_limit_exceeded (429) to the concurrency message (#374)', async () => {
    vi.mocked(createSearch).mockRejectedValueOnce(
      apiError(429, 'rate_limit_exceeded'),
    );
    await submitValidSearch();
    expect(
      await screen.findByText(/limite de buscas simultâneas/i),
    ).toBeInTheDocument();
  });

  it('shows a server message on 5xx (#374)', async () => {
    vi.mocked(createSearch).mockRejectedValueOnce(apiError(503, undefined));
    await submitValidSearch();
    expect(
      await screen.findByText(/Falha temporária no servidor/i),
    ).toBeInTheDocument();
  });

  it('navigates back to /searches on cancel', async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole('button', { name: /Cancelar/i }));
    expect(screen.getByTestId('list-page')).toBeInTheDocument();
  });
});
