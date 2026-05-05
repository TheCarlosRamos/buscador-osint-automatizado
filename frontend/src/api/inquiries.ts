import { apiClient } from './client';
import { getCurrentMockUser } from './mock-data';
import { MOCK_INQUIRY_RECORDS, type MockInquiryRecord } from './mock-inquiries-data';
import { apiRuntime } from './runtime';
import type {
  InquiryListItem,
  InquiryListQuery,
  InquiryListResponse,
  InquiryStatus,
} from './types';

function mockDelay(): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, apiRuntime.mockDelayMs);
  });
}

/**
 * Mock RBAC mirroring :func:`backend.src.investigacao.service.list_inqueritos`:
 *
 * - INVESTIGATOR sees inquiries whose ``linkedSearchCreatorIds``
 *   includes their User.id.
 * - SUPERVISOR / ADMINISTRATOR see everything (the team-scope variant
 *   the real backend ships isn't reproduced here — same simplification
 *   ``mock-searches-data.ts`` takes; team-scope refinement lands when
 *   the real-API end-to-end test catches a divergence).
 */
function applyMockRoleScope(catalog: MockInquiryRecord[]): MockInquiryRecord[] {
  const user = getCurrentMockUser();
  if (user.role === 'INVESTIGATOR') {
    return catalog.filter((row) => row.linkedSearchCreatorIds.includes(user.id));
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

export function applyInquiryListQuery(
  rows: MockInquiryRecord[],
  query: InquiryListQuery,
): InquiryListResponse {
  const { page, pageSize, sortDirection, dateFrom, dateTo, code, status } = query;

  let filtered = [...rows];

  if (dateFrom) {
    const start = parseDayStart(dateFrom);
    filtered = filtered.filter((row) => new Date(row.createdAt).getTime() >= start);
  }
  if (dateTo) {
    const end = parseDayEnd(dateTo);
    filtered = filtered.filter((row) => new Date(row.createdAt).getTime() <= end);
  }
  if (code && code.trim()) {
    const needle = code.trim().toLowerCase();
    filtered = filtered.filter((row) => row.code.toLowerCase().includes(needle));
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

function stripMockOnly(record: MockInquiryRecord): InquiryListItem {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const { linkedSearchCreatorIds, ...rest } = record;
  return rest;
}

interface BackendInquiryListItem {
  id: number;
  code: string;
  status: InquiryStatus;
  created_at: string;
  responsible_agent_name: string | null;
  deadline: string | null;
  classification: string | null;
  linked_search_count: number;
}

interface BackendListEnvelope {
  items: BackendInquiryListItem[];
  total: number;
  page: number;
  page_size: number;
}

function mapItem(item: BackendInquiryListItem): InquiryListItem {
  return {
    id: item.id,
    code: item.code,
    status: item.status,
    createdAt: item.created_at,
    responsibleAgentName: item.responsible_agent_name,
    deadline: item.deadline,
    classification: item.classification,
    linkedSearchCount: item.linked_search_count,
  };
}

export async function listInquiries(
  query: InquiryListQuery,
): Promise<InquiryListResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const scoped = applyMockRoleScope(MOCK_INQUIRY_RECORDS);
    return applyInquiryListQuery(scoped, query);
  }

  const response = await apiClient.get<BackendListEnvelope>('/inquiries', {
    params: {
      page: query.page,
      page_size: query.pageSize,
      sort_direction: query.sortDirection,
      date_from: query.dateFrom || undefined,
      date_to: query.dateTo || undefined,
      code: query.code || undefined,
      status: (query.status || undefined) as InquiryStatus | undefined,
    },
  });

  return {
    items: response.data.items.map(mapItem),
    total: response.data.total,
    page: response.data.page,
    pageSize: response.data.page_size,
  };
}
