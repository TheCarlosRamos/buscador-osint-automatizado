import { apiClient } from './client';
import { getCurrentMockUser } from './mock-data';
import { MOCK_SEARCH_RECORDS, type MockSearchRecord } from './mock-searches-data';
import { apiRuntime } from './runtime';
import type {
  SearchListItem,
  SearchListQuery,
  SearchListResponse,
  SearchStatus,
} from './types';

function mockDelay(): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, apiRuntime.mockDelayMs);
  });
}

/**
 * Mock RBAC mirroring ``backend.src.orchestration.service.list_searches``:
 *
 * - INVESTIGATOR sees only ``createdById === user.id``.
 * - SUPERVISOR / ADMINISTRATOR see everything (the team-scope variant
 *   the real backend ships isn't reproduced in mock — same simplification
 *   the dossier mock takes).
 */
function applyMockRoleScope(catalog: MockSearchRecord[]): MockSearchRecord[] {
  const user = getCurrentMockUser();
  if (user.role === 'INVESTIGATOR') {
    return catalog.filter((row) => row.createdById === user.id);
  }
  return catalog;
}

function parseDayStart(isoDate: string): number {
  const [year, month, day] = isoDate.split('-').map(Number);
  return new Date(year, month - 1, day, 0, 0, 0, 0).getTime();
}

function parseDayEnd(isoDate: string): number {
  const [year, month, day] = isoDate.split('-').map(Number);
  return new Date(year, month - 1, day, 23, 59, 59, 999).getTime();
}

export function applySearchListQuery(
  rows: MockSearchRecord[],
  query: SearchListQuery,
): SearchListResponse {
  const {
    page,
    pageSize,
    sortDirection,
    dateFrom,
    dateTo,
    inquiryNumber,
    status,
  } = query;

  let filtered = [...rows];

  if (dateFrom) {
    const start = parseDayStart(dateFrom);
    filtered = filtered.filter(
      (row) => new Date(row.createdAt).getTime() >= start,
    );
  }
  if (dateTo) {
    const end = parseDayEnd(dateTo);
    filtered = filtered.filter(
      (row) => new Date(row.createdAt).getTime() <= end,
    );
  }
  if (inquiryNumber && inquiryNumber.trim()) {
    const needle = inquiryNumber.trim().toLowerCase();
    filtered = filtered.filter((row) =>
      row.inquiryNumber.toLowerCase().includes(needle),
    );
  }
  if (status) {
    filtered = filtered.filter((row) => row.status === status);
  }

  filtered.sort((a, b) => {
    const ta = new Date(a.createdAt).getTime();
    const tb = new Date(b.createdAt).getTime();
    return sortDirection === 'asc' ? ta - tb : tb - ta;
  });

  const total = filtered.length;
  const start = (page - 1) * pageSize;
  const slice = filtered.slice(start, start + pageSize).map(stripMockOnly);

  return { items: slice, total, page, pageSize };
}

function stripMockOnly(record: MockSearchRecord): SearchListItem {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const { createdById, ...rest } = record;
  return rest;
}

interface BackendSearchListItem {
  id: number;
  inquiry_number: string;
  search_terms: string[];
  status: SearchStatus;
  created_at: string;
  created_by_agent_name: string;
  dossier_id: number | null;
}

interface BackendListEnvelope {
  items: BackendSearchListItem[];
  total: number;
  page: number;
  page_size: number;
}

function mapItem(item: BackendSearchListItem): SearchListItem {
  return {
    id: item.id,
    inquiryNumber: item.inquiry_number,
    searchTerms: item.search_terms,
    status: item.status,
    createdAt: item.created_at,
    createdByAgentName: item.created_by_agent_name,
    dossierId: item.dossier_id,
  };
}

export async function listSearches(
  query: SearchListQuery,
): Promise<SearchListResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const scoped = applyMockRoleScope(MOCK_SEARCH_RECORDS);
    return applySearchListQuery(scoped, query);
  }

  const response = await apiClient.get<BackendListEnvelope>('/searches', {
    params: {
      page: query.page,
      page_size: query.pageSize,
      sort_direction: query.sortDirection,
      date_from: query.dateFrom || undefined,
      date_to: query.dateTo || undefined,
      inquiry_number: query.inquiryNumber || undefined,
      status: (query.status || undefined) as SearchStatus | undefined,
    },
  });

  return {
    items: response.data.items.map(mapItem),
    total: response.data.total,
    page: response.data.page,
    pageSize: response.data.page_size,
  };
}
