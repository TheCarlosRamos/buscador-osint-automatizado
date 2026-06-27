import { apiClient } from './client';
import {
  MOCK_SCRAPER_HEALTH,
  MOCK_SCRAPER_HEALTH_HISTORY,
} from './mock-scrapers-data';
import { apiRuntime } from './runtime';
import type {
  ScraperHealthHistoryItem,
  ScraperHealthHistoryListResponse,
  ScraperHealthHistoryQuery,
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
  total_attempts: number;
  proxy_required?: boolean;
}

interface BackendEnvelope {
  items: BackendItem[];
  anonymity_required?: boolean;
  proxy_pool_configured?: boolean;
}

function mapItem(item: BackendItem): ScraperHealthItem {
  return {
    name: item.name,
    status: item.status,
    successRate: item.success_rate,
    avgLatencyMs: item.avg_latency_ms,
    lastCheckAt: item.last_check_at,
    lastFailureReason: item.last_failure_reason,
    totalAttempts: item.total_attempts ?? 0,
    proxyRequired: item.proxy_required ?? false,
  };
}

export async function listScraperHealth(): Promise<ScraperHealthListResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    // Mock dev runs without real workers/proxies; report a benign status so
    // the dashboard doesn't show a spurious anonymity warning offline.
    return {
      items: [...MOCK_SCRAPER_HEALTH],
      anonymityRequired: false,
      proxyPoolConfigured: true,
    };
  }

  const response = await apiClient.get<BackendEnvelope>('/scrapers/health');
  return {
    items: response.data.items.map(mapItem),
    anonymityRequired: response.data.anonymity_required,
    proxyPoolConfigured: response.data.proxy_pool_configured,
  };
}

interface BackendHistoryItem {
  sampled_at: string;
  status: ScraperHealthStatus;
  success_rate: number | null;
  avg_latency_ms: number | null;
  last_failure_reason: string | null;
}

interface BackendHistoryEnvelope {
  items: BackendHistoryItem[];
  total: number;
  page: number;
  page_size: number;
  source: string;
}

function mapHistoryItem(item: BackendHistoryItem): ScraperHealthHistoryItem {
  return {
    sampledAt: item.sampled_at,
    status: item.status,
    successRate: item.success_rate,
    avgLatencyMs: item.avg_latency_ms,
    lastFailureReason: item.last_failure_reason,
  };
}

export async function listScraperHealthHistory(
  query: ScraperHealthHistoryQuery,
): Promise<ScraperHealthHistoryListResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const all = MOCK_SCRAPER_HEALTH_HISTORY[query.source] ?? [];
    const start = (query.page - 1) * query.pageSize;
    const items = all.slice(start, start + query.pageSize);
    return {
      items,
      total: all.length,
      page: query.page,
      pageSize: query.pageSize,
      source: query.source,
    };
  }

  const response = await apiClient.get<BackendHistoryEnvelope>('/scrapers/health', {
    params: {
      history: true,
      source: query.source,
      page: query.page,
      page_size: query.pageSize,
    },
  });
  return {
    items: response.data.items.map(mapHistoryItem),
    total: response.data.total,
    page: response.data.page,
    pageSize: response.data.page_size,
    source: response.data.source,
  };
}
