import { apiClient } from './client';
import { MOCK_ADMIN_USERS } from './mock-admin-users-data';
import { apiRuntime } from './runtime';
import type {
  AdminUserListItem,
  AdminUserListQuery,
  AdminUserListResponse,
  AdminUserStatus,
  CreateAdminUserRequest,
  UpdateAdminUserStatusRequest,
  UserRole,
} from './types';

function mockDelay(): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, apiRuntime.mockDelayMs);
  });
}

let mockCatalogue: AdminUserListItem[] = [...MOCK_ADMIN_USERS];

export function applyAdminUserListQuery(
  rows: AdminUserListItem[],
  query: AdminUserListQuery,
): AdminUserListResponse {
  const { page, pageSize, email, name, role, status, teamId } = query;

  let filtered = [...rows];

  if (email && email.trim()) {
    const needle = email.trim().toLowerCase();
    filtered = filtered.filter((row) =>
      row.email.toLowerCase().includes(needle),
    );
  }
  if (name && name.trim()) {
    const needle = name.trim().toLowerCase();
    filtered = filtered.filter((row) =>
      row.name.toLowerCase().includes(needle),
    );
  }
  if (role) {
    filtered = filtered.filter((row) => row.role === role);
  }
  if (status) {
    filtered = filtered.filter((row) => row.status === status);
  }
  if (teamId !== undefined) {
    filtered = filtered.filter((row) => row.teamId === teamId);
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

interface BackendAdminUserListItem {
  id: number;
  email: string;
  name: string;
  role: UserRole;
  status: AdminUserStatus;
  last_login_at: string | null;
  failed_login_count: number;
  locked_until: string | null;
  team_id: number | null;
  created_at: string;
}

interface BackendListEnvelope {
  items: BackendAdminUserListItem[];
  total: number;
  page: number;
  page_size: number;
}

function mapItem(item: BackendAdminUserListItem): AdminUserListItem {
  return {
    id: item.id,
    email: item.email,
    name: item.name,
    role: item.role,
    status: item.status,
    lastLoginAt: item.last_login_at,
    failedLoginCount: item.failed_login_count,
    lockedUntil: item.locked_until,
    teamId: item.team_id,
    createdAt: item.created_at,
  };
}

export async function listAdminUsers(
  query: AdminUserListQuery,
): Promise<AdminUserListResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    return applyAdminUserListQuery(mockCatalogue, query);
  }

  const response = await apiClient.get<BackendListEnvelope>(
    '/auth/admin/users',
    {
      params: {
        page: query.page,
        page_size: query.pageSize,
        email: query.email || undefined,
        name: query.name || undefined,
        role: query.role || undefined,
        status: query.status || undefined,
        team_id: query.teamId,
      },
    },
  );

  return {
    items: response.data.items.map(mapItem),
    total: response.data.total,
    page: response.data.page,
    pageSize: response.data.page_size,
  };
}

export async function createAdminUser(
  payload: CreateAdminUserRequest,
): Promise<AdminUserListItem> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const nextId = mockCatalogue.reduce((max, u) => Math.max(max, u.id), 0) + 1;
    const created: AdminUserListItem = {
      id: nextId,
      email: payload.email,
      name: payload.name,
      role: payload.role,
      status: payload.status ?? 'active',
      lastLoginAt: null,
      failedLoginCount: 0,
      lockedUntil: null,
      teamId: null,
      createdAt: new Date().toISOString(),
    };
    mockCatalogue = [created, ...mockCatalogue];
    return created;
  }

  const response = await apiClient.post<{
    id: number;
    email: string;
    name: string;
    role: UserRole;
  }>('/auth/admin/users', {
    name: payload.name,
    email: payload.email,
    plain_password: payload.plainPassword,
    role: payload.role,
    status: payload.status ?? 'active',
  });

  return {
    id: response.data.id,
    email: response.data.email,
    name: response.data.name,
    role: response.data.role,
    // Newly-created users have no login activity yet — the create
    // endpoint doesn't return these fields, so we synthesise the empty
    // initial state. The next list refresh will replace this row with
    // the authoritative version.
    status: payload.status ?? 'active',
    lastLoginAt: null,
    failedLoginCount: 0,
    lockedUntil: null,
    teamId: null,
    createdAt: new Date().toISOString(),
  };
}

export async function updateAdminUserStatus(
  userId: number,
  payload: UpdateAdminUserStatusRequest,
): Promise<void> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    mockCatalogue = mockCatalogue.map((row) =>
      row.id === userId ? { ...row, status: payload.status } : row,
    );
    return;
  }

  await apiClient.patch(`/auth/admin/users/${userId}/status`, payload);
}

export async function resetAdminPassword(payload: {
  targetUserId: number;
  newPassword: string;
  adminPasswordConfirmation: string;
}): Promise<void> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    return;
  }

  await apiClient.post('/auth/admin/reset-password', {
    target_user_id: payload.targetUserId,
    new_password: payload.newPassword,
    admin_password_confirmation: payload.adminPasswordConfirmation,
  });
}

/** Test-only helper — resets the in-memory mock catalogue. */
export function __resetAdminUsersMockForTests(): void {
  mockCatalogue = [...MOCK_ADMIN_USERS];
}
