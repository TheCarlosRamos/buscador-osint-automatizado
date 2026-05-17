import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api/runtime', () => ({
  apiRuntime: { useMockApi: false, baseUrl: '/api' },
}));

let capturedOnEvent:
  | ((event: unknown, type: string) => void)
  | null = null;
let capturedStatus: 'idle' | 'connecting' | 'open' | 'error' | 'closed' = 'open';

vi.mock('../lib/useEventStream', () => ({
  useEventStream: (opts: {
    onEvent: (event: unknown, type: string) => void;
  }) => {
    capturedOnEvent = opts.onEvent;
    return { status: capturedStatus, lastError: null };
  },
}));

vi.mock('../api/searches', () => ({
  getSearchStatus: vi.fn(),
  getSearchResults: vi.fn(),
}));
vi.mock('../api/dossiers', () => ({
  getDossierStatusBySearchId: vi.fn(),
}));

import {
  getSearchResults,
  getSearchStatus,
} from '../api/searches';
import { getDossierStatusBySearchId } from '../api/dossiers';
import { SearchProgressPage } from './SearchProgressPage';

function renderAt(searchId: number) {
  return render(
    <MemoryRouter initialEntries={[`/searches/${searchId}`]}>
      <Routes>
        <Route path="/searches/:searchId" element={<SearchProgressPage />} />
        <Route path="/searches" element={<div data-testid="list-page">list</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  capturedOnEvent = null;
  capturedStatus = 'open';
  vi.mocked(getSearchStatus).mockResolvedValue({
    searchId: 4271,
    status: 'running',
    fetchedAt: '2026-05-05T00:00:00Z',
    workers: {},
    auditTrail: [],
  });
  vi.mocked(getSearchResults).mockResolvedValue({
    searchId: 4271,
    status: 'partial',
    sources: [
      { name: 'DODF', resultCount: 12, status: 'success' },
      { name: 'Receita Federal', resultCount: 3, status: 'success' },
      { name: 'TJDFT', resultCount: 0, status: 'failed' },
    ],
    totalResults: 15,
    persons: [
      {
        id: 7001,
        fullName: 'João da Silva',
        firstName: 'João',
        surname: 'Silva',
        aliases: [],
        phones: [],
        emails: [],
        addresses: [],
        confidenceScore: 0.94,
        sources: [],
        createdAt: '2026-04-28T14:30:00Z',
      },
    ],
    raw: {},
  });
  vi.mocked(getDossierStatusBySearchId).mockResolvedValue({
    searchId: 4271,
    state: 'pending',
    dossierId: null,
    classification: null,
    sha256: null,
    createdAt: null,
  });
});

afterEach(() => {
  vi.clearAllMocks();
});

describe('SearchProgressPage', () => {
  it('renders the search header and SSE-connected indicator', async () => {
    renderAt(4271);
    expect(await screen.findByText(/Busca #4271/)).toBeInTheDocument();
    expect(screen.getByText(/SSE conectado/i)).toBeInTheDocument();
  });

  it('updates scraper cards as SCRAPER_* events arrive', async () => {
    renderAt(4271);
    await screen.findByText(/Busca #4271/);

    // Simulate SCRAPER_STARTED for DODF.
    capturedOnEvent?.(
      {
        eventType: 'SCRAPER_STARTED',
        searchId: 4271,
        timestamp: 'now',
        details: { scraper: 'DODF' },
      },
      'SCRAPER_STARTED',
    );
    expect(await screen.findByText('DODF')).toBeInTheDocument();
    // Two "Em execução" labels appear: the global Status row + the
    // DODF scraper card. Just confirm at least one is on the page.
    expect(screen.getAllByText(/Em execução/i).length).toBeGreaterThan(0);

    // Simulate SCRAPER_COMPLETED with a result count.
    capturedOnEvent?.(
      {
        eventType: 'SCRAPER_COMPLETED',
        searchId: 4271,
        timestamp: 'now',
        details: { scraper: 'DODF', resultCount: 12 },
      },
      'SCRAPER_COMPLETED',
    );
    expect(await screen.findByText('12 resultados')).toBeInTheDocument();
    expect(screen.getByText('Sucesso')).toBeInTheDocument();

    // Simulate SCRAPER_FAILED.
    capturedOnEvent?.(
      {
        eventType: 'SCRAPER_FAILED',
        searchId: 4271,
        timestamp: 'now',
        details: { scraper: 'TJDFT', error: 'timeout' },
      },
      'SCRAPER_FAILED',
    );
    expect(await screen.findByText(/Erro: timeout/i)).toBeInTheDocument();
  });

  it('hydrates scraper cards from polling response when SSE is in error state', async () => {
    /* Issue #210 — once the worker tier (#21) populates the
     * ``task:{search_id}:status:{name}`` Redis keys consumed by
     * ``GET /api/searches/{id}/status``, the polling fallback must
     * keep the scraper cards moving even when SSE is dropped.
     *
     * The merge logic in ``SearchProgressPage`` is:
     *   { ...status.workers, ...prev.scrapers }
     * — so any locally-known SSE state wins, but backend rows fill
     * in any missing scrapers when SSE is unavailable.
     *
     * Today (pre-#21) the workers dict comes back empty, so this
     * test exercises the path that becomes load-bearing the moment
     * the worker tier writes its first Redis key. */
    capturedStatus = 'error';
    vi.mocked(getSearchStatus).mockResolvedValue({
      searchId: 4271,
      status: 'running',
      fetchedAt: '2026-05-05T00:00:00Z',
      workers: {
        DODF: { status: 'SUCCESS', resultCount: 7 },
        TJDFT: { status: 'FAILURE', error: 'timeout' },
      },
      auditTrail: [],
    });

    renderAt(4271);

    expect(await screen.findByText('DODF')).toBeInTheDocument();
    expect(screen.getByText('7 resultados')).toBeInTheDocument();
    expect(screen.getByText(/Erro: timeout/i)).toBeInTheDocument();
    // The polling-fallback alert is rendered alongside the cards so
    // the user knows real-time updates are degraded.
    expect(
      screen.getByText(/Conexão em tempo real indisponível/i),
    ).toBeInTheDocument();
  });

  it('reveals results summary + dossier panel after SEARCH_COMPLETED', async () => {
    renderAt(4271);
    await screen.findByText(/Busca #4271/);

    capturedOnEvent?.(
      {
        eventType: 'SEARCH_COMPLETED',
        searchId: 4271,
        timestamp: 'now',
        details: { partial: true },
      },
      'SEARCH_COMPLETED',
    );

    expect(
      await screen.findByText(/Resumo dos resultados/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Geração do dossiê/i)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Gerar dossiê/i }),
    ).toBeInTheDocument();
    expect(screen.getByText('15')).toBeInTheDocument();
    // Issue #56 — Entidades extraídas section renders the persons array.
    expect(
      screen.getByRole('heading', { name: /Entidades extraídas/i }),
    ).toBeInTheDocument();
    expect(screen.getByText('João da Silva')).toBeInTheDocument();
    expect(screen.getByText('0.94')).toBeInTheDocument();
  });

  it('uses scraper counters when the aggregated results payload has no source rows', async () => {
    vi.mocked(getSearchStatus).mockResolvedValue({
      searchId: 4271,
      status: 'completed',
      fetchedAt: '2026-05-05T00:00:00Z',
      workers: {
        dodf: { status: 'SUCCESS', resultCount: 8 },
      },
      auditTrail: [],
    });
    vi.mocked(getSearchResults).mockResolvedValue({
      searchId: 4271,
      status: 'completed',
      sources: [],
      totalResults: 0,
      persons: [],
      raw: {},
    });

    renderAt(4271);

    expect(
      await screen.findByText(/Resumo dos resultados/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Nenhuma fonte respondeu/i)).not.toBeInTheDocument();
    expect(screen.getAllByText('dodf').length).toBeGreaterThan(0);
    expect(screen.getAllByText('8')).toHaveLength(2);
  });

  it('renders an error alert when searchId is invalid', () => {
    render(
      <MemoryRouter initialEntries={['/searches/abc']}>
        <Routes>
          <Route path="/searches/:searchId" element={<SearchProgressPage />} />
        </Routes>
      </MemoryRouter>,
    );
    expect(
      screen.getByText(/identificador da busca informado não é válido/i),
    ).toBeInTheDocument();
  });

  it('shows the polling-fallback alert when SSE drops to error', async () => {
    capturedStatus = 'error';
    renderAt(4271);
    await waitFor(() => {
      expect(
        screen.getByText(/Conexão em tempo real indisponível/i),
      ).toBeInTheDocument();
    });
    expect(screen.getByText(/Modo polling/i)).toBeInTheDocument();
  });
});
