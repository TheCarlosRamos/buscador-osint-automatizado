import type { SearchListItem, SearchStatus } from './types';

export interface MockSearchRecord extends SearchListItem {
  /** Owner id; mirrors ``Search.created_by``. The mock RBAC scope filters
   *  by this so an INVESTIGATOR sees only their own rows, matching what
   *  the real backend does for ``GET /api/searches`` (#176). */
  createdById: number;
}

/**
 * Stable UTC timestamps. Mirrors the dossier fixture's ``Date.UTC`` shape
 * so Playwright visual regression baselines stay deterministic — runtime
 * ``new Date()`` would shift the rendered "Criada em" cell every test run.
 */
function fixedDate(year: number, month: number, day: number, hour: number, minute: number): string {
  return new Date(Date.UTC(year, month - 1, day, hour, minute, 0)).toISOString();
}

/**
 * Mock catalogue covering the three roles defined in
 * ``MOCK_USERS_BY_LOGIN_EMAIL`` (``mock-data.ts``):
 *
 * - id 1 — administrador (sees all)
 * - id 2 — investigador (sees only own)
 * - id 3 — supervisor (sees all in mock; the team-scope variant the
 *   real backend ships in #163 isn't reproduced here, see the comment
 *   on :func:`applyMockRoleScope` in ``dossiers.ts``).
 */
export const MOCK_SEARCH_RECORDS: MockSearchRecord[] = [
  {
    id: 101,
    inquiryNumber: 'PCDF/2026/INQ-1201',
    searchTerms: ['111.444.777-35', 'fulano da silva'],
    status: 'completed',
    createdAt: fixedDate(2026, 4, 28, 14, 30),
    createdByAgentName: 'Investigador Mock',
    createdById: 2,
    dossierId: 4001,
  },
  {
    id: 102,
    inquiryNumber: 'PCDF/2026/INQ-1207',
    searchTerms: ['email@example.com'],
    status: 'dispatched',
    createdAt: fixedDate(2026, 4, 28, 13, 15),
    createdByAgentName: 'Investigador Mock',
    createdById: 2,
    dossierId: null,
  },
  {
    id: 103,
    inquiryNumber: 'PCDF/2026/INQ-1199',
    searchTerms: ['+55 61 99999-1111'],
    status: 'failed',
    createdAt: fixedDate(2026, 4, 28, 10, 45),
    createdByAgentName: 'Supervisor Mock',
    createdById: 3,
    dossierId: null,
  },
  {
    id: 104,
    inquiryNumber: 'PCDF/2025/INQ-0902',
    searchTerms: ['beltrano oliveira', '999.888.777-66'],
    status: 'partial',
    createdAt: fixedDate(2026, 4, 27, 16, 0),
    createdByAgentName: 'Administrador Mock',
    createdById: 1,
    dossierId: 4002,
  },
];

export const MOCK_SEARCH_STATUS_VALUES: SearchStatus[] = [
  'running',
  'dispatched',
  'completed',
  'partial',
  'failed',
];
