/**
 * Tests for the dossier detail empty-state branches (issue #155) and
 * the real-API PDF download swap (issue #154).
 *
 * Vitest + React Testing Library. ``vi.mock('../api/dossiers')`` lets us
 * make ``getDossierById`` return ``null`` (404 path), throw a
 * ``DossierForbiddenError`` (403 path), or throw a generic ``ApiError``
 * (network / 5xx path) without standing up a real backend.
 */

import userEvent from '@testing-library/user-event';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  ApiError,
  DossierDownloadGoneError,
  DossierForbiddenError,
} from '../api/errors';
import { DossierDetailPage } from './DossierDetailPage';

vi.mock('../api/dossiers', () => ({
  getDossierById: vi.fn(),
  getDossierDownloadUrl: vi.fn(),
  reviseDossier: vi.fn(),
}));

vi.mock('../api/runtime', () => ({
  apiRuntime: { useMockApi: false, mockDelayMs: 0, baseUrl: '/api' },
}));

vi.mock('../auth/use-inactivity-timeout', () => ({
  useInactivityTimeout: () => undefined,
}));

import { getDossierById, getDossierDownloadUrl } from '../api/dossiers';

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/dossiers/:id" element={<DossierDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

function makeDetailFixture(): import('../api/types').DossierDetail {
  return {
    id: '42',
    searchId: 7,
    versionNumber: 1,
    isLatestVersion: true,
    supersedesDossierId: null,
    revisionMetadata: {},
    createdAt: '2026-04-01T12:00:00Z',
    inquiryNumber: 'INQ-2026-001',
    searchTerms: ['12345678901'],
    status: 'completed',
    createdByAgentName: 'Alice',
    evidenceItems: [{ id: 'e1', title: 'DODF', sha256: 'a'.repeat(64), personIds: [] }],
    sources: [],
    persons: [],
    versions: [
      {
        id: '42',
        versionNumber: 1,
        status: 'completed',
        backendStatus: 'FINAL',
        isLatestVersion: true,
        createdAt: '2026-04-01T12:00:00Z',
        sha256: 'b'.repeat(64),
      },
    ],
  };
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

describe('DossierDetailPage real-API PDF download (#154)', () => {
  beforeEach(() => {
    vi.mocked(getDossierById).mockReset();
    vi.mocked(getDossierDownloadUrl).mockReset();
  });

  it('navigates to the presigned URL on successful download', async () => {
    vi.mocked(getDossierById).mockResolvedValueOnce(makeDetailFixture());
    vi.mocked(getDossierDownloadUrl).mockResolvedValueOnce({
      downloadUrl: 'https://example-minio/buscas/1/dossier/abc.pdf?Sig=z',
      expiresAt: '2026-05-04T12:05:00Z',
    });

    // Spy ``window.location.assign`` — jsdom defines it as a stub, so
    // override with a vi.fn before render.
    const assignSpy = vi.fn();
    Object.defineProperty(window, 'location', {
      value: { assign: assignSpy },
      writable: true,
    });

    renderAt('/dossiers/42');

    const button = await screen.findByRole('button', { name: /Baixar PDF/i });
    await userEvent.click(button);

    await waitFor(() => {
      expect(assignSpy).toHaveBeenCalledWith(
        'https://example-minio/buscas/1/dossier/abc.pdf?Sig=z',
      );
    });
  });

  it('renders a dedicated message on 410 (storage object missing)', async () => {
    vi.mocked(getDossierById).mockResolvedValueOnce(makeDetailFixture());
    vi.mocked(getDossierDownloadUrl).mockRejectedValueOnce(
      new DossierDownloadGoneError({
        endpoint: '/dossiers/42/pdf',
        method: 'GET',
        details: { detail: 'storage_object_missing' },
      }),
    );

    renderAt('/dossiers/42');

    const button = await screen.findByRole('button', { name: /Baixar PDF/i });
    await userEvent.click(button);

    await waitFor(() => {
      expect(screen.getByText(/não está mais disponível/i)).toBeInTheDocument();
    });
  });

  it('renders a dedicated message on 403 from the download endpoint', async () => {
    vi.mocked(getDossierById).mockResolvedValueOnce(makeDetailFixture());
    vi.mocked(getDossierDownloadUrl).mockRejectedValueOnce(
      new DossierForbiddenError({
        endpoint: '/dossiers/42/pdf',
        method: 'GET',
        details: { detail: 'insufficient_role' },
      }),
    );

    renderAt('/dossiers/42');

    const button = await screen.findByRole('button', { name: /Baixar PDF/i });
    await userEvent.click(button);

    await waitFor(() => {
      expect(
        screen.getByText(/permissão para baixar este dossiê/i),
      ).toBeInTheDocument();
    });
  });
});
