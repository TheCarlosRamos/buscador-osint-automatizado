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
import { render, screen, waitFor, within } from '@testing-library/react';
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
  getDossierVersionHistory: vi.fn(),
  reviseDossier: vi.fn(),
  approveDossier: vi.fn(),
  streamDossierPdf: vi.fn(),
}));

vi.mock('../api/runtime', () => ({
  apiRuntime: { useMockApi: false, mockDelayMs: 0, baseUrl: '/api' },
}));

vi.mock('../auth/use-inactivity-timeout', () => ({
  useInactivityTimeout: () => undefined,
}));

import {
  getDossierById,
  getDossierDownloadUrl,
  getDossierVersionHistory,
  reviseDossier,
  streamDossierPdf,
} from '../api/dossiers';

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
    createdAt: '2026-04-01T12:00:00Z',
    inquiryNumber: 'INQ-2026-001',
    searchTerms: ['12345678901'],
    status: 'completed',
    createdByAgentName: 'Alice',
    isLatestVersion: true,
    versionNumber: 1,
    parentDossierId: null,
    evidenceItems: [
      {
        id: '1',
        title: 'DODF',
        sha256: 'a'.repeat(64),
        previewUrl: 'data:image/png;base64,abc',
        personIds: ['9001'],
      },
    ],
    collectionResults: [
      {
        id: '10',
        sourceName: 'Receita Federal',
        status: 'success',
        title: 'Joao da Silva',
        subtitle: 'CPF mascarado',
        summaryFields: [
          { label: 'Nome', value: 'Joao da Silva' },
          { label: 'CPF', value: '123.***.***-**' },
        ],
        technicalData: { nome: 'Joao da Silva', cpf: '123.***.***-**' },
        personIds: ['9001'],
        collectedAt: '2026-04-01T12:05:00Z',
      },
    ],
    sources: [],
    persons: [
      {
        id: 9001,
        fullName: 'Joao da Silva',
        firstName: 'Joao',
        surname: 'Silva',
        aliases: [],
        phones: [],
        emails: [],
        addresses: [],
        confidenceScore: 0.91,
        sources: ['Receita Federal'],
        createdAt: '2026-04-01T12:00:00Z',
      },
    ],
  };
}

describe('DossierDetailPage empty-state branches', () => {
  beforeEach(() => {
    vi.mocked(getDossierById).mockReset();
    vi.mocked(getDossierVersionHistory).mockReset();
    vi.mocked(getDossierVersionHistory).mockResolvedValue([]);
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
    expect(screen.queryByText('Dossiê não encontrado')).not.toBeInTheDocument();
  });

  it('renders the "não encontrado" branch when getDossierById returns null', async () => {
    vi.mocked(getDossierById).mockResolvedValueOnce(null);

    renderAt('/dossiers/missing');

    await waitFor(() => {
      expect(screen.getByText('Dossiê não encontrado')).toBeInTheDocument();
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
    expect(screen.queryByText('Dossiê não encontrado')).not.toBeInTheDocument();
  });
});

describe('DossierDetailPage real-API PDF download (#154 / #335)', () => {
  beforeEach(() => {
    vi.mocked(getDossierById).mockReset();
    vi.mocked(streamDossierPdf).mockReset();
    vi.mocked(getDossierVersionHistory).mockReset();
    vi.mocked(getDossierVersionHistory).mockResolvedValue([]);
  });

  it('triggers an <a download> click (no popup-blocked window.open) on success', async () => {
    vi.mocked(getDossierById).mockResolvedValueOnce(makeDetailFixture());
    vi.mocked(streamDossierPdf).mockResolvedValueOnce(
      new Blob(['%PDF-1.4'], { type: 'application/pdf' }),
    );

    // #335: the download must NOT use ``window.open`` (popup blockers
    // swallow it after the awaited fetch). It should create a blob URL and
    // click a synthetic anchor instead. Spy both to assert the contract.
    const openSpy = vi.fn();
    vi.stubGlobal('open', openSpy);
    const createUrlSpy = vi.fn(() => 'blob:mock-url');
    const revokeUrlSpy = vi.fn();
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: createUrlSpy,
      revokeObjectURL: revokeUrlSpy,
    });
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => undefined);

    renderAt('/dossiers/42');

    const button = await screen.findByRole('button', { name: /Baixar PDF/i });
    await userEvent.click(button);

    await waitFor(() => {
      expect(streamDossierPdf).toHaveBeenCalledWith('42');
    });
    expect(createUrlSpy).toHaveBeenCalled();
    expect(clickSpy).toHaveBeenCalled();
    expect(openSpy).not.toHaveBeenCalled();

    clickSpy.mockRestore();
  });

  it('renders a dedicated message on 410 (storage object missing)', async () => {
    vi.mocked(getDossierById).mockResolvedValueOnce(makeDetailFixture());
    vi.mocked(streamDossierPdf).mockRejectedValueOnce(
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
    vi.mocked(streamDossierPdf).mockRejectedValueOnce(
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

describe('DossierDetailPage dossier revision workflow (#245)', () => {
  beforeEach(() => {
    vi.mocked(getDossierById).mockReset();
    vi.mocked(getDossierDownloadUrl).mockReset();
    vi.mocked(getDossierVersionHistory).mockReset();
    vi.mocked(reviseDossier).mockReset();
    vi.mocked(getDossierVersionHistory).mockResolvedValue([]);
  });

  it('marks items for removal without hiding them and submits the revision payload', async () => {
    vi.mocked(getDossierById).mockResolvedValueOnce(makeDetailFixture());
    vi.mocked(reviseDossier).mockResolvedValueOnce({
      searchId: 7,
      dossierId: '43',
      revisedFromDossierId: '42',
      statusUrl: '/api/dossiers/7/status',
      streamUrl: '/api/events/stream?search_id=7',
    });

    renderAt('/dossiers/42');

    await userEvent.click(
      await screen.findByRole('button', { name: /Revisar Dossiê/i }),
    );

    const dialog = screen.getByRole('dialog', { name: /Revisar Dossiê/i });
    expect(within(dialog).getAllByText(/DODF/).length).toBeGreaterThan(0);
    expect(within(dialog).getAllByText('Joao da Silva').length).toBeGreaterThan(
      0,
    );
    expect(within(dialog).queryByText(/"cpf"/)).not.toBeInTheDocument();

    const removeButtons = within(dialog).getAllByRole('button', {
      name: 'Remover',
    });
    await userEvent.click(removeButtons[0]);
    await userEvent.click(removeButtons[1]);

    expect(within(dialog).getAllByText(/DODF/).length).toBeGreaterThan(0);
    expect(
      within(dialog).getByText((_content, element) =>
        Boolean(
          element?.tagName.toLowerCase() === 'p' &&
            element.textContent?.includes('2 itens selecionados para remoção'),
        ),
      ),
    ).toBeInTheDocument();
    expect(within(dialog).getAllByRole('button', { name: 'Desfazer' })).toHaveLength(
      2,
    );

    const confirm = within(dialog).getByRole('button', {
      name: /Confirmar Revisão/i,
    });
    expect(confirm).toBeDisabled();

    await userEvent.type(
      within(dialog).getByLabelText(/Justificativa da Revisão/i),
      'Remocao de resultados fora de escopo',
    );
    expect(confirm).toBeEnabled();

    await userEvent.click(
      within(dialog).getByRole('button', { name: /Ver dados técnicos/i }),
    );
    expect(within(dialog).getByText(/"cpf"/)).toBeInTheDocument();

    await userEvent.click(confirm);

    await waitFor(() => {
      expect(reviseDossier).toHaveBeenCalledWith({
        searchId: 7,
        dossierId: '42',
        justification: 'Remocao de resultados fora de escopo',
        excludedEvidenceIds: ['1'],
        excludedResultIds: ['10'],
      });
    });
    expect(await screen.findByText(/Nova versão em processamento: 43/)).toBeInTheDocument();
  });

  it('renders version history with superseded versions still downloadable', async () => {
    vi.mocked(getDossierById).mockResolvedValueOnce(makeDetailFixture());
    vi.mocked(getDossierVersionHistory).mockResolvedValueOnce([
      {
        id: '42',
        searchId: 7,
        versionNumber: 2,
        status: 'completed',
        isLatestVersion: true,
        createdAt: '2026-04-02T12:00:00Z',
        createdByAgentName: 'Alice',
        omittedEvidenceCount: 1,
        omittedResultCount: 1,
      },
      {
        id: '41',
        searchId: 7,
        versionNumber: 1,
        status: 'completed',
        isLatestVersion: false,
        createdAt: '2026-04-01T12:00:00Z',
        createdByAgentName: 'Alice',
        revisionJustification: 'Versao substituida por revisao posterior.',
        omittedEvidenceCount: 0,
        omittedResultCount: 0,
      },
    ]);

    renderAt('/dossiers/42');

    expect(
      await screen.findByText('Versão Substituída / Antiga'),
    ).toBeInTheDocument();
    expect(screen.getByText('Versão Atual')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Baixar PDF' })).toHaveLength(
      3,
    );
  });
});
