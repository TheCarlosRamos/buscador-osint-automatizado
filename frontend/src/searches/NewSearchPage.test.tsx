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

const VALID_INQUIRY = '0001-2026.0001.12345.0001';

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

  it('renders friendly message on 422 from the backend', async () => {
    const user = userEvent.setup();
    vi.mocked(createSearch).mockRejectedValueOnce(
      new ApiError({
        message: '422',
        status: 422,
        code: 'VALIDATION',
        endpoint: '/searches',
        method: 'POST',
        retryable: false,
        details: null,
      }),
    );
    renderPage();

    await user.type(
      screen.getByLabelText(/Número do inquérito/i),
      VALID_INQUIRY,
    );
    await user.type(screen.getByLabelText(/Nome completo/i), 'Joana');
    await user.click(screen.getByRole('button', { name: /Iniciar busca/i }));

    expect(
      await screen.findByText(/Algum campo é inválido/i),
    ).toBeInTheDocument();
  });

  it('navigates back to /searches on cancel', async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole('button', { name: /Cancelar/i }));
    expect(screen.getByTestId('list-page')).toBeInTheDocument();
  });
});
