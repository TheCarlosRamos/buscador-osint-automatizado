import { apiClient } from './client';
import { MOCK_SCRAPER_HEALTH } from './mock-scrapers-data';
import { apiRuntime } from './runtime';
import type {
  ScraperHealthItem,
  ScraperHealthListResponse,
  ScraperHealthStatus,
} from './types';

function mockDelay(): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, apiRuntime.mockDelayMs);
  });
}

interface BackendItem {
  name: string;
  status: ScraperHealthStatus;
  success_rate: number | null;
  avg_latency_ms: number | null;
  last_check_at: string | null;
  last_failure_reason: string | null;
}

interface BackendEnvelope {
  items: BackendItem[];
}

function mapItem(item: BackendItem): ScraperHealthItem {
  return {
    name: item.name,
    status: item.status,
    successRate: item.success_rate,
    avgLatencyMs: item.avg_latency_ms,
    lastCheckAt: item.last_check_at,
    lastFailureReason: item.last_failure_reason,
  };
}

export async function listScraperHealth(): Promise<ScraperHealthListResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    return { items: [...MOCK_SCRAPER_HEALTH] };
  }

  const response = await apiClient.get<BackendEnvelope>('/scrapers/health');
  return { items: response.data.items.map(mapItem) };
}
