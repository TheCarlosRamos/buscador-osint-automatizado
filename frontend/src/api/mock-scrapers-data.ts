import type { ScraperHealthHistoryItem, ScraperHealthItem } from './types';

function fixedDate(year: number, month: number, day: number, hour: number, minute: number): string {
  return new Date(Date.UTC(year, month - 1, day, hour, minute, 0)).toISOString();
}

/**
 * Mock catalogue covering each ``ScraperHealthStatus`` value so the
 * dashboard renders a representative card grid (one healthy, one
 * degraded, one broken, one unknown). Stable UTC timestamps keep
 * Playwright baselines deterministic.
 */
export const MOCK_SCRAPER_HEALTH: ScraperHealthItem[] = [
  {
    name: 'cnpj-public-registry',
    status: 'ACTIVE',
    successRate: 0.987,
    avgLatencyMs: 412,
    lastCheckAt: fixedDate(2026, 4, 28, 14, 25),
    lastFailureReason: null,
    totalAttempts: 142,
    proxyRequired: false,
  },
  {
    name: 'social-search-x',
    status: 'DEGRADED',
    successRate: 0.621,
    avgLatencyMs: 2890,
    lastCheckAt: fixedDate(2026, 4, 28, 14, 23),
    lastFailureReason: 'HTTP 429 from upstream — rate-limited',
    totalAttempts: 37,
    proxyRequired: true,
  },
  {
    name: 'darkweb-mirror-pool',
    status: 'BROKEN',
    successRate: 0.014,
    avgLatencyMs: 8120,
    lastCheckAt: fixedDate(2026, 4, 28, 14, 18),
    lastFailureReason: 'TLS handshake timeout after 30s',
    totalAttempts: 71,
    proxyRequired: true,
  },
  {
    name: 'legacy-no-telemetry',
    status: 'UNKNOWN',
    successRate: null,
    avgLatencyMs: null,
    lastCheckAt: null,
    lastFailureReason: null,
    totalAttempts: 1,
    proxyRequired: false,
  },
];

/**
 * Per-source history fixture covering 24 hourly samples (#189). Stable
 * UTC timestamps and deterministic metric drift keep mock-mode renders
 * identical across reloads, so the sparkline modal can be Playwright-snapshotted
 * without baseline churn. Sources without history (e.g. ``legacy-no-telemetry``
 * which has never been scraped) are intentionally absent.
 */
function buildMockHistory(
  baseSuccessRate: number | null,
  baseLatencyMs: number | null,
  status: ScraperHealthHistoryItem['status'],
  lastFailureReason: string | null,
): ScraperHealthHistoryItem[] {
  const samples: ScraperHealthHistoryItem[] = [];
  for (let i = 0; i < 24; i += 1) {
    // Stamp samples 1h apart, latest first — matches the live ordering.
    const sampledAt = fixedDate(2026, 4, 28, 14 - i, 25);
    const drift = Math.sin(i / 3) * 0.02;
    samples.push({
      sampledAt,
      status,
      successRate: baseSuccessRate === null ? null : Math.max(0, Math.min(1, baseSuccessRate + drift)),
      avgLatencyMs: baseLatencyMs === null ? null : Math.round(baseLatencyMs * (1 + drift)),
      lastFailureReason: i === 0 ? lastFailureReason : null,
    });
  }
  return samples;
}

export const MOCK_SCRAPER_HEALTH_HISTORY: Record<string, ScraperHealthHistoryItem[]> = {
  'cnpj-public-registry': buildMockHistory(0.987, 412, 'ACTIVE', null),
  'social-search-x': buildMockHistory(
    0.621,
    2890,
    'DEGRADED',
    'HTTP 429 from upstream — rate-limited',
  ),
  'darkweb-mirror-pool': buildMockHistory(
    0.014,
    8120,
    'BROKEN',
    'TLS handshake timeout after 30s',
  ),
};
