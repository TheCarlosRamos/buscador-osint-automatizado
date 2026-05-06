import type { AdminUserListItem } from './types';

function fixedDate(year: number, month: number, day: number, hour: number, minute: number): string {
  return new Date(Date.UTC(year, month - 1, day, hour, minute, 0)).toISOString();
}

/**
 * Mock catalogue. Keeps stable UTC timestamps so Playwright visual
 * regression baselines stay deterministic. Five rows is enough to cover
 * the role mix + a locked / inactive variant.
 */
export const MOCK_ADMIN_USERS: AdminUserListItem[] = [
  {
    id: 1,
    email: 'admin@pcdf.test',
    name: 'Administrador Mock',
    role: 'ADMINISTRATOR',
    status: 'active',
    lastLoginAt: fixedDate(2026, 4, 28, 14, 35),
    failedLoginCount: 0,
    lockedUntil: null,
    teamId: null,
    createdAt: fixedDate(2025, 12, 1, 9, 0),
  },
  {
    id: 2,
    email: 'investigator@pcdf.test',
    name: 'Investigador Mock',
    role: 'INVESTIGATOR',
    status: 'active',
    lastLoginAt: fixedDate(2026, 4, 28, 13, 12),
    failedLoginCount: 0,
    lockedUntil: null,
    teamId: 1,
    createdAt: fixedDate(2025, 12, 5, 10, 30),
  },
  {
    id: 3,
    email: 'supervisor@pcdf.test',
    name: 'Supervisor Mock',
    role: 'SUPERVISOR',
    status: 'active',
    lastLoginAt: fixedDate(2026, 4, 27, 17, 45),
    failedLoginCount: 0,
    lockedUntil: null,
    teamId: 1,
    createdAt: fixedDate(2025, 12, 5, 10, 35),
  },
  {
    id: 4,
    email: 'inactive-agent@pcdf.test',
    name: 'Agente Inativo',
    role: 'INVESTIGATOR',
    status: 'inactive',
    lastLoginAt: fixedDate(2025, 12, 15, 8, 30),
    failedLoginCount: 0,
    lockedUntil: null,
    teamId: 2,
    createdAt: fixedDate(2025, 11, 20, 14, 0),
  },
  {
    id: 5,
    email: 'locked-agent@pcdf.test',
    name: 'Agente Bloqueado',
    role: 'INVESTIGATOR',
    status: 'active',
    lastLoginAt: fixedDate(2026, 4, 26, 9, 0),
    failedLoginCount: 5,
    lockedUntil: fixedDate(2026, 4, 28, 16, 0),
    teamId: 2,
    createdAt: fixedDate(2025, 12, 10, 11, 0),
  },
];
