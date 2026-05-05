import type { ScraperHealthItem } from './types';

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
  },
  {
    name: 'social-search-x',
    status: 'DEGRADED',
    successRate: 0.621,
    avgLatencyMs: 2890,
    lastCheckAt: fixedDate(2026, 4, 28, 14, 23),
    lastFailureReason: 'HTTP 429 from upstream — rate-limited',
  },
  {
    name: 'darkweb-mirror-pool',
    status: 'BROKEN',
    successRate: 0.014,
    avgLatencyMs: 8120,
    lastCheckAt: fixedDate(2026, 4, 28, 14, 18),
    lastFailureReason: 'TLS handshake timeout after 30s',
  },
  {
    name: 'legacy-no-telemetry',
    status: 'UNKNOWN',
    successRate: null,
    avgLatencyMs: null,
    lastCheckAt: null,
    lastFailureReason: null,
  },
];
