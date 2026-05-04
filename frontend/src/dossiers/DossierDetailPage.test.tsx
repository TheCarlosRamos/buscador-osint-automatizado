/**
 * Tests for the dossier detail empty-state branches (issue #155).
 *
 * Vitest + React Testing Library. ``vi.mock('../api/dossiers')`` lets us
 * make ``getDossierById`` return ``null`` (404 path), throw a
 * ``DossierForbiddenError`` (403 path), or throw a generic ``ApiError``
 * (network / 5xx path) without standing up a real backend.
 */

import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiError, DossierForbiddenError } from '../api/errors';
import { DossierDetailPage } from './DossierDetailPage';

vi.mock('../api/dossiers', () => ({
  getDossierById: vi.fn(),
}));

vi.mock('../auth/use-inactivity-timeout', () => ({
  useInactivityTimeout: () => undefined,
}));

import { getDossierById } from '../api/dossiers';

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/dossiers/:id" element={<DossierDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('DossierDetailPage empty-state branches', () => {
  beforeEach(() => {
    vi.mocked(getDossierById).mockReset();
  });

  it('renders the "acesso negado" branch on DossierForbiddenError', async () => {
    vi.mocked(getDossierById).mockRejectedValueOnce(
      new DossierForbiddenError({
        endpoint: '/dossiers/42',
        method: 'GET',
        details: { detail: 'insufficient_role' },
      }),
    );

    renderAt('/dossiers/42');

    await waitFor(() => {
      expect(screen.getByText('Acesso negado')).toBeInTheDocument();
    });
    expect(
      screen.getByText(/Você não tem permissão para visualizar/),
    ).toBeInTheDocument();
    // The 404 message must NOT also render — issue #155's whole point.
    expect(screen.queryByText('Dossier nao encontrado')).not.toBeInTheDocument();
  });

  it('renders the "não encontrado" branch when getDossierById returns null', async () => {
    vi.mocked(getDossierById).mockResolvedValueOnce(null);

    renderAt('/dossiers/missing');

    await waitFor(() => {
      expect(screen.getByText('Dossier nao encontrado')).toBeInTheDocument();
    });
    expect(screen.queryByText('Acesso negado')).not.toBeInTheDocument();
  });

  it('renders the generic error alert on a non-403/404 ApiError', async () => {
    vi.mocked(getDossierById).mockRejectedValueOnce(
      new ApiError({
        message: 'boom',
        status: 500,
        code: 'HTTP_500',
        endpoint: '/dossiers/42',
        method: 'GET',
        retryable: true,
        details: null,
      }),
    );

    renderAt('/dossiers/42');

    await waitFor(() => {
      expect(screen.getByText('Erro ao carregar')).toBeInTheDocument();
    });
    expect(screen.queryByText('Acesso negado')).not.toBeInTheDocument();
    expect(screen.queryByText('Dossier nao encontrado')).not.toBeInTheDocument();
  });
});
