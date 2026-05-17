import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../api/dossiers', () => ({
  createDossier: vi.fn(),
  getDossierDownloadUrl: vi.fn(),
  getDossierStatusBySearchId: vi.fn(),
}));

vi.mock('../../api/runtime', () => ({
  apiRuntime: { useMockApi: false },
}));

import {
  createDossier,
  getDossierDownloadUrl,
  getDossierStatusBySearchId,
} from '../../api/dossiers';
import { DossierGenerationPanel } from './DossierGenerationPanel';

beforeEach(() => {
  vi.clearAllMocks();
});

describe('DossierGenerationPanel', () => {
  it('calls createDossier with the selected classification on click', async () => {
    const user = userEvent.setup();
    vi.mocked(createDossier).mockResolvedValueOnce({
      searchId: 1,
      statusUrl: '/api/dossiers/1/status',
      streamUrl: '/api/events/stream?search_id=1',
    });
    const onStarted = vi.fn();
    render(
      <DossierGenerationPanel
        searchId={1}
        state="idle"
        dossier={null}
        onGenerationStarted={onStarted}
      />,
    );

    await user.selectOptions(
      screen.getByLabelText(/Classificação/i),
      'CONFIDENTIAL',
    );
    await user.click(screen.getByRole('button', { name: /Gerar dossiê/i }));

    await waitFor(() => {
      expect(createDossier).toHaveBeenCalledWith({
        searchId: 1,
        classification: 'CONFIDENTIAL',
      });
    });
    expect(onStarted).toHaveBeenCalledWith(
      'CONFIDENTIAL',
      expect.objectContaining({ searchId: 1 }),
    );
  });

  it('renders in-progress state when state is draft', () => {
    render(
      <DossierGenerationPanel
        searchId={1}
        state="draft"
        dossier={null}
        onGenerationStarted={vi.fn()}
      />,
    );
    expect(screen.getByText(/Gerando dossiê/i)).toBeInTheDocument();
  });

  it('passes refreshed dossier status back to the page', async () => {
    const user = userEvent.setup();
    const onStatusRefreshed = vi.fn();
    vi.mocked(getDossierStatusBySearchId).mockResolvedValueOnce({
      searchId: 1,
      state: 'final',
      dossierId: 7001,
      classification: 'RESTRICTED',
      sha256: 'abc123sha',
      createdAt: '2026-05-05T00:00:00Z',
    });

    render(
      <DossierGenerationPanel
        searchId={1}
        state="draft"
        dossier={null}
        onGenerationStarted={vi.fn()}
        onStatusRefreshed={onStatusRefreshed}
      />,
    );

    await user.click(screen.getByRole('button', { name: /Atualizar status/i }));

    await waitFor(() => {
      expect(getDossierStatusBySearchId).toHaveBeenCalledWith(1);
      expect(onStatusRefreshed).toHaveBeenCalledWith(
        expect.objectContaining({ state: 'final', dossierId: 7001 }),
      );
    });
  });

  it('renders the SHA-256 and Baixar button when state is final', async () => {
    const user = userEvent.setup();
    vi.mocked(getDossierDownloadUrl).mockResolvedValueOnce({
      downloadUrl: 'https://minio/presigned',
      expiresAt: '2026-05-05T00:00:00Z',
    });
    render(
      <DossierGenerationPanel
        searchId={1}
        state="final"
        dossier={{
          searchId: 1,
          state: 'final',
          dossierId: 7001,
          classification: 'RESTRICTED',
          sha256: 'abc123sha',
          createdAt: '2026-05-05T00:00:00Z',
        }}
        onGenerationStarted={vi.fn()}
      />,
    );
    expect(screen.getByText(/SHA-256: abc123sha/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Baixar dossiê/i }));

    // Verify the API call lands; the redirect itself uses
    // ``window.location.assign`` which jsdom marks non-configurable, so
    // we don't intercept it directly. The presigned-URL fetch is the
    // load-bearing assertion (existing ``DossierDetailPage`` behaviour
    // is the reference).
    await waitFor(() => {
      expect(getDossierDownloadUrl).toHaveBeenCalledWith('7001');
    });
  });
});
