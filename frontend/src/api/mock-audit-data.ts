import type { AuditLogItem } from './types';

/**
 * Stable UTC timestamps so Playwright visual regression baselines stay
 * deterministic. Mirrors the dossier / searches mock fixture conventions.
 */
function fixedDate(year: number, month: number, day: number, hour: number, minute: number): string {
  return new Date(Date.UTC(year, month - 1, day, hour, minute, 0)).toISOString();
}

/**
 * Mock catalogue. The visible subset depends on the logged-in role:
 * ADMINISTRATOR sees every row, SUPERVISOR sees only same-team actor
 * rows (mock-mode reproduces the simple "everything except the system
 * row" rule — the team-scope variant the real backend ships isn't
 * reproduced here, same simplification as the dossier mock).
 */
export const MOCK_AUDIT_RECORDS: AuditLogItem[] = [
  {
    id: 9001,
    createdAt: fixedDate(2026, 4, 28, 14, 35),
    actor: 'user:2',
    action: 'dossier.create',
    userId: 2,
    userName: 'Investigador Mock',
    targetTable: 'dossiers',
    targetId: '4001',
    sourceIp: '10.0.0.42',
    userAgent: 'Mozilla/5.0 (X11; Linux x86_64)',
    payload: {
      classification: 'CONFIDENTIAL',
      size_bytes: 384220,
    },
  },
  {
    id: 9002,
    createdAt: fixedDate(2026, 4, 28, 14, 22),
    actor: 'user:2',
    action: 'search.orchestrate.dispatch',
    userId: 2,
    userName: 'Investigador Mock',
    targetTable: 'searches',
    targetId: '101',
    sourceIp: '10.0.0.42',
    userAgent: 'Mozilla/5.0 (X11; Linux x86_64)',
    payload: {
      inquiry_number: 'PCDF/2026/INQ-1201',
      cpf_last_4: '7735',
      criteria_count: 2,
    },
  },
  {
    id: 9003,
    createdAt: fixedDate(2026, 4, 28, 13, 50),
    actor: 'user:3',
    action: 'dossier.access_denied',
    userId: 3,
    userName: 'Supervisor Mock',
    targetTable: 'dossiers',
    targetId: '4099',
    sourceIp: '10.0.0.7',
    userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0)',
    payload: {
      requester_role: 'SUPERVISOR',
      owner_id: 8,
    },
  },
  {
    id: 9004,
    createdAt: fixedDate(2026, 4, 28, 12, 15),
    actor: 'system:etl',
    action: 'etl.start',
    userId: null,
    userName: null,
    targetTable: 'etl_runs',
    targetId: '512',
    sourceIp: null,
    userAgent: null,
    payload: {
      pipeline: 'social-public',
      run_id: 512,
    },
  },
  {
    id: 9005,
    createdAt: fixedDate(2026, 4, 28, 9, 5),
    actor: 'user:1',
    action: 'auth.login',
    userId: 1,
    userName: 'Administrador Mock',
    targetTable: 'users',
    targetId: '1',
    sourceIp: '10.0.0.1',
    userAgent: 'Mozilla/5.0 (Windows NT 10.0)',
    payload: {
      login_method: 'password',
    },
  },
];
