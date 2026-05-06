/**
 * Issue #189 — ScrapersHistoryModal coverage.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type {
  ScraperHealthHistoryItem,
  ScraperHealthHistoryListResponse,
} from '../api/types';
import { ScrapersHistoryModal } from './ScrapersHistoryModal';

vi.mock('../api/scrapers', () => ({
  listScraperHealthHistory: vi.fn(),
}));

import { listScraperHealthHistory } from '../api/scrapers';

function makeItem(overrides: Partial<ScraperHealthHistoryItem> = {}): ScraperHealthHistoryItem {
  return {
    sampledAt: '2026-04-28T14:25:00Z',
    status: 'ACTIVE',
    successRate: 0.987,
    avgLatencyMs: 412,
    lastFailureReason: null,
    ...overrides,
  };
}

function makeResponse(
  items: ScraperHealthHistoryItem[],
  overrides: Partial<ScraperHealthHistoryListResponse> = {},
): ScraperHealthHistoryListResponse {
  return {
    items,
    total: items.length,
    page: 1,
    pageSize: 20,
    source: 'cnpj-public-registry',
    ...overrides,
  };
}

describe('ScrapersHistoryModal', () => {
  beforeEach(() => {
    vi.mocked(listScraperHealthHistory).mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('fetches the first page on mount with the source name', async () => {
    vi.mocked(listScraperHealthHistory).mockResolvedValueOnce(
      makeResponse([makeItem()]),
    );

    render(
      <ScrapersHistoryModal
        sourceName="cnpj-public-registry"
        onClose={() => undefined}
      />,
    );

    await waitFor(() =>
      expect(listScraperHealthHistory).toHaveBeenCalledWith({
        source: 'cnpj-public-registry',
        page: 1,
        pageSize: 20,
      }),
    );
  });

  it('renders an empty state when no samples exist', async () => {
    vi.mocked(listScraperHealthHistory).mockResolvedValueOnce(
      makeResponse([]),
    );

    render(
      <ScrapersHistoryModal
        sourceName="legacy-no-telemetry"
        onClose={() => undefined}
      />,
    );

    await waitFor(() => {
      expect(
        screen.getByText('Sem amostras registradas para esta fonte ainda.'),
      ).toBeInTheDocument();
    });
  });

  it('renders the sparklines and table when samples are returned', async () => {
    vi.mocked(listScraperHealthHistory).mockResolvedValueOnce(
      makeResponse([
        makeItem({ sampledAt: '2026-04-28T14:25:00Z', successRate: 0.99 }),
        makeItem({ sampledAt: '2026-04-28T13:25:00Z', successRate: 0.97 }),
      ]),
    );

    render(
      <ScrapersHistoryModal
        sourceName="cnpj-public-registry"
        onClose={() => undefined}
      />,
    );

    await waitFor(() => {
      expect(
        screen.getByLabelText(/Sparkline da taxa de sucesso/i),
      ).toBeInTheDocument();
    });
    expect(
      screen.getByLabelText(/Sparkline da latência média/i),
    ).toBeInTheDocument();
  });

  it('advances to the next page when "Próxima" is clicked', async () => {
    vi.mocked(listScraperHealthHistory)
      .mockResolvedValueOnce(
        makeResponse([makeItem()], { total: 30, page: 1 }),
      )
      .mockResolvedValueOnce(
        makeResponse([makeItem()], { total: 30, page: 2 }),
      );

    render(
      <ScrapersHistoryModal
        sourceName="cnpj-public-registry"
        onClose={() => undefined}
      />,
    );

    await waitFor(() =>
      expect(listScraperHealthHistory).toHaveBeenCalledTimes(1),
    );

    const next = await screen.findByRole('button', { name: 'Próxima' });
    fireEvent.click(next);

    await waitFor(() => {
      expect(listScraperHealthHistory).toHaveBeenLastCalledWith({
        source: 'cnpj-public-registry',
        page: 2,
        pageSize: 20,
      });
    });
  });

  it('disables "Anterior" on the first page and "Próxima" on the last', async () => {
    vi.mocked(listScraperHealthHistory).mockResolvedValueOnce(
      makeResponse([makeItem()], { total: 5, page: 1 }),
    );

    render(
      <ScrapersHistoryModal
        sourceName="cnpj-public-registry"
        onClose={() => undefined}
      />,
    );

    await waitFor(() =>
      expect(listScraperHealthHistory).toHaveBeenCalled(),
    );

    const prev = await screen.findByRole('button', { name: 'Anterior' });
    const next = await screen.findByRole('button', { name: 'Próxima' });
    // Only 5 samples total at pageSize 20 → one page, both ends disabled.
    expect(prev).toBeDisabled();
    expect(next).toBeDisabled();
  });

  it('shows the error alert when the fetch rejects', async () => {
    vi.mocked(listScraperHealthHistory).mockRejectedValueOnce(
      new Error('boom'),
    );

    render(
      <ScrapersHistoryModal
        sourceName="cnpj-public-registry"
        onClose={() => undefined}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Erro ao carregar')).toBeInTheDocument();
    });
  });

  it('calls onClose when the backdrop is clicked', async () => {
    vi.mocked(listScraperHealthHistory).mockResolvedValueOnce(
      makeResponse([makeItem()]),
    );
    const onClose = vi.fn();

    const { container } = render(
      <ScrapersHistoryModal
        sourceName="cnpj-public-registry"
        onClose={onClose}
      />,
    );

    await waitFor(() =>
      expect(listScraperHealthHistory).toHaveBeenCalled(),
    );

    const backdrop = container.querySelector('.admin-modal-backdrop')!;
    fireEvent.click(backdrop);
    expect(onClose).toHaveBeenCalled();
  });
});
