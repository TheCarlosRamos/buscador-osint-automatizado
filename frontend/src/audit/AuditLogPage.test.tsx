/**
 * Issue #177 — AuditLogPage component coverage.
 *
 * The frontend doesn't enforce the SUPERVISOR/ADMIN role here — that's
 * the route-level RoleGuard's job (covered by ``RoleGuard.test.tsx``).
 * These tests assert the page faithfully renders whatever
 * ``listAuditLogs`` returns, plus the filter / pagination / details
 * expansion contracts.
 */

import userEvent from '@testing-library/user-event';
import { render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type {
  AuditLogItem,
  AuditLogListResponse,
  AuditLogQuery,
} from '../api/types';
import { AuditLogPage } from './AuditLogPage';

vi.mock('../api/audit', () => ({
  listAuditLogs: vi.fn(),
  verifyAuditLogChain: vi.fn(),
}));

vi.mock('../auth/use-inactivity-timeout', () => ({
  useInactivityTimeout: () => undefined,
}));

import { listAuditLogs, verifyAuditLogChain } from '../api/audit';

const MOCK_ROW_HASH = `${'a'.repeat(62)}01`;
const MOCK_PREV_HASH = `${'b'.repeat(62)}02`;

function makeItem(overrides: Partial<AuditLogItem> = {}): AuditLogItem {
  return {
    id: 1,
    createdAt: '2026-04-28T14:00:00Z',
    actor: 'user:42',
    action: 'dossier.create',
    userId: 42,
    userName: 'Ana Silva',
    targetTable: 'dossiers',
    targetId: '4001',
    sourceIp: '10.0.0.1',
    userAgent: 'Mozilla/5.0',
    payload: { trace: 'item-row' },
    rowHash: MOCK_ROW_HASH,
    prevHash: MOCK_PREV_HASH,
    ...overrides,
  };
}

function makeResponse(
  items: AuditLogItem[],
  overrides: Partial<AuditLogListResponse> = {},
): AuditLogListResponse {
  return {
    items,
    total: items.length,
    page: 1,
    pageSize: 20,
    ...overrides,
  };
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/audit-log']}>
      <Routes>
        <Route path="/audit-log" element={<AuditLogPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('AuditLogPage', () => {
  beforeEach(() => {
    vi.mocked(listAuditLogs).mockReset();
    vi.mocked(verifyAuditLogChain).mockReset();
  });

  it('renders rows returned by listAuditLogs', async () => {
    vi.mocked(listAuditLogs).mockResolvedValueOnce(
      makeResponse([
        makeItem({ id: 1, action: 'dossier.create', userName: 'Ana Silva' }),
        makeItem({
          id: 2,
          action: 'auth.login',
          userName: 'Bruno Costa',
          targetTable: 'users',
          targetId: '7',
        }),
      ]),
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Ana Silva')).toBeInTheDocument();
    });
    expect(screen.getByText('Bruno Costa')).toBeInTheDocument();
    const table = screen.getByRole('table');
    expect(within(table).getByText('dossier.create')).toBeInTheDocument();
    expect(within(table).getByText('auth.login')).toBeInTheDocument();
    // Both rows show the DB immutability badge with hash chain reference.
    expect(within(table).getAllByText('Imutável (DB)')).toHaveLength(2);
    expect(within(table).getAllByText(/^Hash: /)).toHaveLength(2);
  });

  it('calls verifyAuditLogChain when the SHA-256 verify button is clicked', async () => {
    vi.mocked(listAuditLogs).mockResolvedValueOnce(
      makeResponse([
        makeItem({ id: 1, action: 'dossier.create', userName: 'Ana Silva' }),
      ]),
    );
    vi.mocked(verifyAuditLogChain).mockResolvedValueOnce({
      isValid: true,
      message: 'All hashes verified successfully',
      rowsVerified: 12,
      tamperingDetails: null,
    });

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Ana Silva')).toBeInTheDocument();
    });

    await userEvent.click(
      screen.getByRole('button', { name: 'Verificar cadeia SHA-256' }),
    );

    await waitFor(() => {
      expect(verifyAuditLogChain).toHaveBeenCalledTimes(1);
      expect(screen.getByText('Cadeia íntegra')).toBeInTheDocument();
      expect(screen.getByText(/Linhas analisadas: 12/)).toBeInTheDocument();
    });
  });

  it('renders the actor mono fallback when userName is null', async () => {
    vi.mocked(listAuditLogs).mockResolvedValueOnce(
      makeResponse([
        makeItem({
          id: 1,
          actor: 'system:etl',
          userId: null,
          userName: null,
          action: 'etl.start',
        }),
      ]),
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('system:etl')).toBeInTheDocument();
    });
  });

  it('expands and collapses the details row when "Detalhes" is clicked', async () => {
    vi.mocked(listAuditLogs).mockResolvedValueOnce(
      makeResponse([
        makeItem({
          id: 1,
          payload: { classification: 'CONFIDENTIAL', size_bytes: 384220 },
        }),
      ]),
    );

    renderPage();
    await waitFor(() => {
      expect(screen.getByText('Ana Silva')).toBeInTheDocument();
    });

    const toggle = screen.getByRole('button', { name: 'Detalhes' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');

    await userEvent.click(toggle);

    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    // Payload renders as pretty-printed JSON inside a <pre> — use a regex
    // because testing-library's getByText defaults to whole-element match.
    expect(screen.getByText(/CONFIDENTIAL/)).toBeInTheDocument();
    expect(screen.getByText(/384220/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Ocultar' }));

    expect(
      screen.getByRole('button', { name: 'Detalhes' }),
    ).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText(/CONFIDENTIAL/)).not.toBeInTheDocument();
  });

  it('dispatches the correct query when filters are applied', async () => {
    vi.mocked(listAuditLogs).mockResolvedValue(makeResponse([]));

    renderPage();

    await waitFor(() => expect(listAuditLogs).toHaveBeenCalledTimes(1));

    await userEvent.type(screen.getByLabelText('Ação'), 'dossier.create');
    await userEvent.type(screen.getByLabelText('ID do usuário'), '42');
    await userEvent.type(screen.getByLabelText('Tabela alvo'), 'dossiers');

    await userEvent.click(
      screen.getByRole('button', { name: 'Aplicar filtros' }),
    );

    await waitFor(() => expect(listAuditLogs).toHaveBeenCalledTimes(2));
    const lastCall = vi.mocked(listAuditLogs).mock
      .calls[1]![0] as AuditLogQuery;
    expect(lastCall.action).toBe('dossier.create');
    expect(lastCall.userId).toBe('42');
    expect(lastCall.targetTable).toBe('dossiers');
    expect(lastCall.page).toBe(1);
  });

  it('renders the empty-catalog state when no rows + no filters', async () => {
    vi.mocked(listAuditLogs).mockResolvedValueOnce(makeResponse([]));

    renderPage();

    await waitFor(() => {
      expect(
        screen.getByText('Trilha vazia para o seu escopo'),
      ).toBeInTheDocument();
    });
  });

  it('switches to the "filtered with no results" state when a filter is active', async () => {
    vi.mocked(listAuditLogs).mockResolvedValueOnce(makeResponse([]));

    renderPage();
    await waitFor(() => expect(listAuditLogs).toHaveBeenCalledTimes(1));

    vi.mocked(listAuditLogs).mockResolvedValueOnce(makeResponse([]));
    await userEvent.type(screen.getByLabelText('Ação'), 'no.such.action');
    await userEvent.click(
      screen.getByRole('button', { name: 'Aplicar filtros' }),
    );

    await waitFor(() =>
      expect(
        screen.getByText('Nenhum resultado para os filtros'),
      ).toBeInTheDocument(),
    );
  });

  it('shows the error alert when listAuditLogs rejects', async () => {
    vi.mocked(listAuditLogs).mockRejectedValueOnce(new Error('boom'));

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Erro ao carregar')).toBeInTheDocument();
    });
    expect(
      screen.getByText(/Não foi possível carregar a trilha de auditoria/),
    ).toBeInTheDocument();
  });
});
