import type { InquiryListItem, InquiryStatus } from './types';

export interface MockInquiryRecord extends InquiryListItem {
  /**
   * Mirrors backend RBAC scope: the page is visible to a user when
   * any id in this list matches their User.id (mirroring the
   * ``Inquiry.id IN (SELECT inquiry_id FROM searches WHERE created_by=...)``
   * subquery in :func:`backend.src.investigacao.service.list_inqueritos`).
   * SUPERVISOR scope additionally checks team membership of these ids
   * against the requester's team in :func:`applyMockRoleScope`.
   */
  linkedSearchCreatorIds: number[];
}

/** Stable UTC timestamps so Playwright baselines stay deterministic. */
function fixedDate(year: number, month: number, day: number, hour: number, minute: number): string {
  return new Date(Date.UTC(year, month - 1, day, hour, minute, 0)).toISOString();
}

/**
 * Mock catalogue covering the three roles defined in
 * ``MOCK_USERS_BY_LOGIN_EMAIL`` (``mock-data.ts``):
 *
 * - id 1 — administrator (sees all)
 * - id 2 — investigator (sees inquiries linked to own searches)
 * - id 3 — supervisor (sees own + team scope; the team-scope variant
 *   the real backend ships isn't reproduced here — the mock takes the
 *   simplification ``mock-searches-data.ts`` already established and
 *   shows supervisors the full catalogue).
 */
export const MOCK_INQUIRY_RECORDS: MockInquiryRecord[] = [
  {
    id: 5001,
    code: '0001-2026.0001.12345.0001',
    status: 'open',
    createdAt: fixedDate(2026, 4, 28, 14, 30),
    responsibleAgentName: 'Investigador Mock',
    deadline: '2026-07-30',
    classification: 'RESTRICTED',
    linkedSearchCount: 2,
    linkedSearchCreatorIds: [2],
  },
  {
    id: 5002,
    code: '0001-2026.0001.12346.0001',
    status: 'open',
    createdAt: fixedDate(2026, 4, 27, 10, 15),
    // Implicitly created (#214) — no responsible agent assigned yet.
    responsibleAgentName: null,
    deadline: null,
    classification: null,
    linkedSearchCount: 1,
    linkedSearchCreatorIds: [2],
  },
  {
    id: 5003,
    code: '0002-2025.0001.99999.0001',
    status: 'closed',
    createdAt: fixedDate(2026, 4, 20, 9, 0),
    responsibleAgentName: 'Supervisor Mock',
    deadline: '2026-04-30',
    classification: 'CONFIDENTIAL',
    linkedSearchCount: 4,
    linkedSearchCreatorIds: [3],
  },
  {
    id: 5004,
    code: '0003-2026.0001.55555.0001',
    status: 'suspended',
    createdAt: fixedDate(2026, 4, 15, 8, 45),
    responsibleAgentName: 'Administrador Mock',
    deadline: '2026-12-31',
    classification: 'PUBLIC',
    linkedSearchCount: 1,
    linkedSearchCreatorIds: [1],
  },
];

export const MOCK_INQUIRY_STATUS_VALUES: InquiryStatus[] = [
  'open',
  'closed',
  'suspended',
];
