/**
 * Issue #179 — ScrapersHealthPage component coverage.
 */

import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type {
  ScraperHealthItem,
  ScraperHealthListResponse,
} from '../api/types';
import { ScrapersHealthPage } from './ScrapersHealthPage';

vi.mock('../api/scrapers', () => ({
  listScraperHealth: vi.fn(),
  listScraperHealthHistory: vi.fn(),
}));

vi.mock('../auth/use-inactivity-timeout', () => ({
  useInactivityTimeout: () => undefined,
}));

import { listScraperHealth, listScraperHealthHistory } from '../api/scrapers';

function makeItem(overrides: Partial<ScraperHealthItem> = {}): ScraperHealthItem {
  return {
    name: 'cnpj-public-registry',
    status: 'ACTIVE',
    successRate: 0.987,
    avgLatencyMs: 412,
    lastCheckAt: '2026-04-28T14:25:00Z',
    lastFailureReason: null,
    totalAttempts: 10,
    proxyRequired: false,
    ...overrides,
  };
}

function makeResponse(items: ScraperHealthItem[]): ScraperHealthListResponse {
  return { items };
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/admin/scrapers']}>
      <Routes>
        <Route path="/admin/scrapers" element={<ScrapersHealthPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

function setVisibility(state: 'visible' | 'hidden') {
  Object.defineProperty(document, 'visibilityState', {
    configurable: true,
    get: () => state,
  });
  document.dispatchEvent(new Event('visibilitychange'));
}

describe('ScrapersHealthPage', () => {
  beforeEach(() => {
    // Real timers by default — fake timers stall ``waitFor`` because
    // testing-library's polling relies on real timers internally. Only
    // the two auto-refresh tests opt into fake timers locally.
    vi.useRealTimers();
    vi.mocked(listScraperHealth).mockReset();
    vi.mocked(listScraperHealthHistory).mockReset();
    setVisibility('visible');
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('warns when no egress proxy is configured and anonymity is off (#337)', async () => {
    vi.mocked(listScraperHealth).mockResolvedValueOnce({
      items: [makeItem({ name: 'cnpj-public-registry', status: 'ACTIVE' })],
      anonymityRequired: false,
      proxyPoolConfigured: false,
    });

    renderPage();

    expect(
      await screen.findByText(/podem sair sem proxy/i),
    ).toBeInTheDocument();
  });

  it('does not warn when a proxy pool is configured (#337)', async () => {
    vi.mocked(listScraperHealth).mockResolvedValueOnce({
      items: [makeItem({ name: 'cnpj-public-registry', status: 'ACTIVE' })],
      anonymityRequired: true,
      proxyPoolConfigured: true,
    });

    renderPage();

    await screen.findByText('cnpj-public-registry');
    expect(screen.queryByText(/Anonimização de egresso/i)).not.toBeInTheDocument();
  });

  it('shows a "Sem proxy" chip on proxy-dependent sources when no pool is configured (#400)', async () => {
    vi.mocked(listScraperHealth).mockResolvedValueOnce({
      items: [
        makeItem({ name: 'linkedin', proxyRequired: true }),
        makeItem({ name: 'cnpj-public-registry', proxyRequired: false }),
      ],
      anonymityRequired: false,
      proxyPoolConfigured: false,
    });

    renderPage();

    const linkedinCard = (
      await screen.findByText('linkedin')
    ).closest('article')!;
    const chip = within(linkedinCard).getByText('⚠ Sem proxy');
    expect(chip).toBeInTheDocument();
    expect(chip).toHaveAttribute(
      'title',
      'Este scraper requer proxy residencial. Configure PROXY_POOL_URLS para ativá-lo.',
    );

    // A source that does not require a proxy gets no chip.
    const cnpjCard = screen
      .getByText('cnpj-public-registry')
      .closest('article')!;
    expect(within(cnpjCard).queryByText('⚠ Sem proxy')).not.toBeInTheDocument();
  });

  it('does not show the "Sem proxy" chip when a proxy pool is configured (#400)', async () => {
    vi.mocked(listScraperHealth).mockResolvedValueOnce({
      items: [makeItem({ name: 'linkedin', proxyRequired: true })],
      anonymityRequired: true,
      proxyPoolConfigured: true,
    });

    renderPage();

    await screen.findByText('linkedin');
    expect(screen.queryByText('⚠ Sem proxy')).not.toBeInTheDocument();
  });

  it('renders one card per source colour-coded by status', async () => {
    vi.mocked(listScraperHealth).mockResolvedValueOnce(
      makeResponse([
        makeItem({ name: 'cnpj-public-registry', status: 'ACTIVE' }),
        makeItem({
          name: 'social-search-x',
          status: 'DEGRADED',
          successRate: 0.62,
        }),
        makeItem({
          name: 'darkweb-mirror-pool',
          status: 'BROKEN',
          successRate: 0.014,
        }),
        makeItem({
          name: 'legacy-no-telemetry',
          status: 'UNKNOWN',
          successRate: null,
          avgLatencyMs: null,
          lastCheckAt: null,
          totalAttempts: 1,
        }),
      ]),
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('cnpj-public-registry')).toBeInTheDocument();
    });
    expect(screen.getAllByRole('listitem')).toHaveLength(4);
    // Status badges render the localised label.
    expect(screen.getByText('Ativo')).toBeInTheDocument();
    expect(screen.getByText('Degradado')).toBeInTheDocument();
    expect(screen.getByText('Quebrado')).toBeInTheDocument();
    expect(screen.getByText('Aguardando (1/2 amostras)')).toBeInTheDocument();
  });

  it('formats success rate as a percentage and latency >= 1s as seconds', async () => {
    vi.mocked(listScraperHealth).mockResolvedValueOnce(
      makeResponse([
        makeItem({
          name: 'social-search-x',
          successRate: 0.621,
          avgLatencyMs: 2890,
        }),
      ]),
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('social-search-x')).toBeInTheDocument();
    });
    const card = screen.getByRole('listitem');
    expect(within(card).getByText('62.1%')).toBeInTheDocument();
    expect(within(card).getByText('2.89 s')).toBeInTheDocument();
  });

  it('renders em-dash placeholders when telemetry is null', async () => {
    vi.mocked(listScraperHealth).mockResolvedValueOnce(
      makeResponse([
        makeItem({
          name: 'legacy-no-telemetry',
          status: 'UNKNOWN',
          successRate: null,
          avgLatencyMs: null,
          lastCheckAt: null,
        }),
      ]),
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('legacy-no-telemetry')).toBeInTheDocument();
    });
    const card = screen.getByRole('listitem');
    // All four metric cells should be em-dash placeholders: success
    // rate, latency, last check, and (no current failure) última falha.
    const dashes = within(card)
      .getAllByText('—');
    expect(dashes.length).toBeGreaterThanOrEqual(3);
  });

  it('surfaces the last failure reason on a degraded card (#188)', async () => {
    vi.mocked(listScraperHealth).mockResolvedValueOnce(
      makeResponse([
        makeItem({
          name: 'social-search-x',
          status: 'DEGRADED',
          lastFailureReason: 'HTTP 429 from upstream — rate-limited',
        }),
      ]),
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('social-search-x')).toBeInTheDocument();
    });
    const card = screen.getByRole('listitem');
    expect(
      within(card).getByText('HTTP 429 from upstream — rate-limited'),
    ).toBeInTheDocument();
  });

  it('renders the empty-catalog state when no sources are registered', async () => {
    vi.mocked(listScraperHealth).mockResolvedValueOnce(makeResponse([]));

    renderPage();

    await waitFor(() => {
      expect(
        screen.getByText('Nenhum scraper registrado'),
      ).toBeInTheDocument();
    });
  });

  it('shows the error alert when listScraperHealth rejects', async () => {
    vi.mocked(listScraperHealth).mockRejectedValueOnce(new Error('boom'));

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Erro ao carregar')).toBeInTheDocument();
    });
  });

  it('opens the history modal for the right source on "Ver histórico" (#189)', async () => {
    vi.mocked(listScraperHealth).mockResolvedValueOnce(
      makeResponse([
        makeItem({ name: 'cnpj-public-registry' }),
        makeItem({ name: 'social-search-x', status: 'DEGRADED' }),
      ]),
    );
    vi.mocked(listScraperHealthHistory).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      pageSize: 20,
      source: 'social-search-x',
    });

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('social-search-x')).toBeInTheDocument();
    });

    const socialCard = screen.getByText('social-search-x').closest('article')!;
    fireEvent.click(within(socialCard).getByRole('button', { name: 'Ver histórico' }));

    await waitFor(() => {
      expect(listScraperHealthHistory).toHaveBeenCalledWith({
        source: 'social-search-x',
        page: 1,
        pageSize: 20,
      });
    });
    // Modal title surfaces the source name.
    expect(screen.getByText('Histórico — social-search-x')).toBeInTheDocument();
  });

  it('pauses auto-refresh when the tab becomes hidden', async () => {
    vi.mocked(listScraperHealth).mockResolvedValue(
      makeResponse([makeItem()]),
    );

    renderPage();
    await waitFor(() => expect(listScraperHealth).toHaveBeenCalledTimes(1));

    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      // Tab goes into the background.
      act(() => {
        setVisibility('hidden');
      });

      // The interval should be cleared — advancing makes no call.
      await act(async () => {
        await vi.advanceTimersByTimeAsync(120_000);
      });
      expect(listScraperHealth).toHaveBeenCalledTimes(1);

      // Coming back to the foreground triggers an immediate refetch.
      // Switch back to real timers so the refetch promise resolves.
      vi.useRealTimers();
      act(() => {
        setVisibility('visible');
      });
      await waitFor(() => expect(listScraperHealth).toHaveBeenCalledTimes(2));
    } finally {
      vi.useRealTimers();
    }
  });
});
