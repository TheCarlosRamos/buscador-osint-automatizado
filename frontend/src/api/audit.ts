import { apiClient } from './client';
import { getCurrentMockUser } from './mock-data';
import { MOCK_AUDIT_RECORDS } from './mock-audit-data';
import { apiRuntime } from './runtime';
import type {
  AuditLogItem,
  AuditLogListResponse,
  AuditLogQuery,
} from './types';

function mockDelay(): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, apiRuntime.mockDelayMs);
  });
}

function parseDayStart(isoDate: string): number {
  const [year, month, day] = isoDate.split('-').map(Number);
  return new Date(year, month - 1, day, 0, 0, 0, 0).getTime();
}

function parseDayEnd(isoDate: string): number {
  const [year, month, day] = isoDate.split('-').map(Number);
  return new Date(year, month - 1, day, 23, 59, 59, 999).getTime();
}

/**
 * Mock RBAC mirroring ``backend.src.audit.service.list_audit_logs``:
 *
 * - INVESTIGATOR shouldn't reach here in real flow — RoleGuard at
 *   ``/audit-log`` blocks the route. In mock the helper still checks
 *   so a dev that bypasses the route (typing the URL directly) gets
 *   an empty visibility set rather than seeing other agents' actions.
 * - SUPERVISOR / ADMINISTRATOR see everything in mock (the team-scope
 *   variant the real backend ships isn't reproduced — same
 *   simplification the dossier mock takes).
 */
function applyMockRoleScope(catalog: AuditLogItem[]): AuditLogItem[] {
  const user = getCurrentMockUser();
  if (user.role === 'INVESTIGATOR') {
    return [];
  }
  return catalog;
}

export function applyAuditLogQuery(
  rows: AuditLogItem[],
  query: AuditLogQuery,
): AuditLogListResponse {
  const {
    page,
    pageSize,
    action,
    userId,
    targetTable,
    targetId,
    dateFrom,
    dateTo,
  } = query;

  let filtered = [...rows];

  if (action && action.trim()) {
    const needle = action.trim();
    filtered = filtered.filter((row) => row.action === needle);
  }
  if (userId && userId.trim()) {
    const parsed = Number.parseInt(userId, 10);
    if (Number.isFinite(parsed)) {
      filtered = filtered.filter((row) => row.userId === parsed);
    }
  }
  if (targetTable && targetTable.trim()) {
    filtered = filtered.filter((row) => row.targetTable === targetTable.trim());
  }
  if (targetId && targetId.trim()) {
    filtered = filtered.filter((row) => row.targetId === targetId.trim());
  }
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

  // Default ordering matches the backend: newest first, ties broken by id.
  filtered.sort((a, b) => {
    const ta = new Date(a.createdAt).getTime();
    const tb = new Date(b.createdAt).getTime();
    return tb - ta || b.id - a.id;
  });

  const total = filtered.length;
  const start = (page - 1) * pageSize;
  const slice = filtered.slice(start, start + pageSize);

  return { items: slice, total, page, pageSize };
}

interface BackendAuditLogItem {
  id: number;
  created_at: string;
  actor: string;
  action: string;
  user_id: number | null;
  user_name: string | null;
  target_table: string | null;
  target_id: string | null;
  source_ip: string | null;
  user_agent: string | null;
  payload: Record<string, unknown>;
  row_hash: string;
  prev_hash: string;
}

interface BackendListEnvelope {
  items: BackendAuditLogItem[];
  total: number;
  page: number;
  page_size: number;
}

function mapItem(item: BackendAuditLogItem): AuditLogItem {
  return {
    id: item.id,
    createdAt: item.created_at,
    actor: item.actor,
    action: item.action,
    userId: item.user_id,
    userName: item.user_name,
    targetTable: item.target_table,
    targetId: item.target_id,
    sourceIp: item.source_ip,
    userAgent: item.user_agent,
    payload: item.payload ?? {},
    rowHash: item.row_hash,
    prevHash: item.prev_hash,
  };
}

export async function listAuditLogs(
  query: AuditLogQuery,
): Promise<AuditLogListResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const scoped = applyMockRoleScope(MOCK_AUDIT_RECORDS);
    return applyAuditLogQuery(scoped, query);
  }

  const response = await apiClient.get<BackendListEnvelope>('/audit-logs', {
    params: {
      page: query.page,
      page_size: query.pageSize,
      action: query.action || undefined,
      user_id: query.userId || undefined,
      target_table: query.targetTable || undefined,
      target_id: query.targetId || undefined,
      date_from: query.dateFrom || undefined,
      date_to: query.dateTo || undefined,
    },
  });

  return {
    items: response.data.items.map(mapItem),
    total: response.data.total,
    page: response.data.page,
    pageSize: response.data.page_size,
  };
}
