/**
 * Issue #178 — GerenciarUsuariosPage component coverage.
 *
 * The frontend doesn't enforce ADMINISTRATOR-only — that's the
 * RoleGuard's job (covered separately). These tests assert the page
 * faithfully renders whatever ``listAdminUsers`` returns and exercises
 * the three row-action mutations via mocks.
 */

import userEvent from '@testing-library/user-event';
import { render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type {
  AdminUserListItem,
  AdminUserListResponse,
} from '../api/types';
import { GerenciarUsuariosPage } from './GerenciarUsuariosPage';

vi.mock('../api/admin-users', () => ({
  listAdminUsers: vi.fn(),
  createAdminUser: vi.fn(),
  updateAdminUserStatus: vi.fn(),
  resetAdminPassword: vi.fn(),
}));

vi.mock('../auth/use-inactivity-timeout', () => ({
  useInactivityTimeout: () => undefined,
}));

import {
  createAdminUser,
  listAdminUsers,
  resetAdminPassword,
  updateAdminUserStatus,
} from '../api/admin-users';

function makeItem(overrides: Partial<AdminUserListItem> = {}): AdminUserListItem {
  return {
    id: 1,
    email: 'agent@pcdf.test',
    name: 'Agente Mock',
    role: 'INVESTIGATOR',
    status: 'active',
    lastLoginAt: '2026-04-28T12:00:00Z',
    failedLoginCount: 0,
    lockedUntil: null,
    teamId: 1,
    createdAt: '2025-12-01T10:00:00Z',
    ...overrides,
  };
}

function makeResponse(
  items: AdminUserListItem[],
  overrides: Partial<AdminUserListResponse> = {},
): AdminUserListResponse {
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
    <MemoryRouter initialEntries={['/admin/users']}>
      <Routes>
        <Route path="/admin/users" element={<GerenciarUsuariosPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('GerenciarUsuariosPage', () => {
  beforeEach(() => {
    vi.mocked(listAdminUsers).mockReset();
    vi.mocked(createAdminUser).mockReset();
    vi.mocked(updateAdminUserStatus).mockReset();
    vi.mocked(resetAdminPassword).mockReset();
  });

  it('renders rows returned by listAdminUsers', async () => {
    vi.mocked(listAdminUsers).mockResolvedValueOnce(
      makeResponse([
        makeItem({ id: 1, email: 'admin@pcdf.test', role: 'ADMINISTRATOR' }),
        makeItem({
          id: 2,
          email: 'inv@pcdf.test',
          role: 'INVESTIGATOR',
          status: 'inactive',
        }),
      ]),
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('admin@pcdf.test')).toBeInTheDocument();
    });
    expect(screen.getByText('inv@pcdf.test')).toBeInTheDocument();
    const table = screen.getByRole('table');
    expect(within(table).getByText('Inativo')).toBeInTheDocument();
    expect(within(table).getByText('ADMINISTRATOR')).toBeInTheDocument();
  });

  it('shows the locked-until label when a row carries lockedUntil', async () => {
    vi.mocked(listAdminUsers).mockResolvedValueOnce(
      makeResponse([
        makeItem({
          id: 1,
          lockedUntil: '2026-04-28T16:00:00Z',
          failedLoginCount: 5,
        }),
      ]),
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByText(/Até/)).toBeInTheDocument();
    });
  });

  it('opens the create-user modal and posts a new user', async () => {
    vi.mocked(listAdminUsers).mockResolvedValue(makeResponse([]));
    vi.mocked(createAdminUser).mockResolvedValueOnce(
      makeItem({
        id: 99,
        email: 'novo@pcdf.test',
        name: 'Novo Usuário',
      }),
    );

    renderPage();
    await waitFor(() => expect(listAdminUsers).toHaveBeenCalledTimes(1));

    await userEvent.click(
      screen.getByRole('button', { name: 'Criar usuário' }),
    );

    // Scope queries to the modal — the page also has a filter form
    // with "E-mail" / "Nome" inputs that collide on label-based lookups.
    const dialog = within(screen.getByRole('dialog'));
    await userEvent.type(dialog.getByLabelText('Nome'), 'Novo Usuário');
    await userEvent.type(dialog.getByLabelText('E-mail'), 'novo@pcdf.test');
    await userEvent.type(
      dialog.getByLabelText('Senha inicial'),
      'strong-pass-1',
    );

    await userEvent.click(dialog.getByRole('button', { name: 'Criar' }));

    await waitFor(() => expect(createAdminUser).toHaveBeenCalledTimes(1));
    const args = vi.mocked(createAdminUser).mock.calls[0]![0];
    expect(args.email).toBe('novo@pcdf.test');
    expect(args.role).toBe('INVESTIGATOR');
    // Triggers a list refresh after creation.
    await waitFor(() => expect(listAdminUsers).toHaveBeenCalledTimes(2));
    // Success alert shown.
    expect(
      await screen.findByText(/Usuário "Novo Usuário" criado/),
    ).toBeInTheDocument();
  });

  it('opens the status modal and patches the user', async () => {
    vi.mocked(listAdminUsers).mockResolvedValue(
      makeResponse([makeItem({ id: 7, email: 'target@pcdf.test' })]),
    );
    vi.mocked(updateAdminUserStatus).mockResolvedValueOnce();

    renderPage();
    await waitFor(() => {
      expect(screen.getByText('target@pcdf.test')).toBeInTheDocument();
    });

    await userEvent.click(
      screen.getByRole('button', { name: 'Alterar status' }),
    );
    await userEvent.selectOptions(
      screen.getByLabelText('Novo status'),
      'inactive',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Aplicar' }));

    await waitFor(() =>
      expect(updateAdminUserStatus).toHaveBeenCalledTimes(1),
    );
    const [userId, payload] = vi.mocked(updateAdminUserStatus).mock.calls[0]!;
    expect(userId).toBe(7);
    expect(payload).toEqual({ status: 'inactive' });
  });

  it('opens the reset-password modal and posts the reset', async () => {
    vi.mocked(listAdminUsers).mockResolvedValue(
      makeResponse([makeItem({ id: 7, email: 'target@pcdf.test' })]),
    );
    vi.mocked(resetAdminPassword).mockResolvedValueOnce();

    renderPage();
    await waitFor(() => {
      expect(screen.getByText('target@pcdf.test')).toBeInTheDocument();
    });

    await userEvent.click(
      screen.getByRole('button', { name: 'Resetar senha' }),
    );

    // Once open, scope to the dialog so the modal's submit button (also
    // labeled "Resetar senha") doesn't collide with the row action.
    const dialog = within(screen.getByRole('dialog'));
    await userEvent.type(
      dialog.getByLabelText('Nova senha do alvo'),
      'strong-pass-1',
    );
    await userEvent.type(
      dialog.getByLabelText(/Sua senha de administrador/),
      'admin-confirm-1',
    );
    await userEvent.click(
      dialog.getByRole('button', { name: 'Resetar senha' }),
    );

    await waitFor(() => expect(resetAdminPassword).toHaveBeenCalledTimes(1));
    const args = vi.mocked(resetAdminPassword).mock.calls[0]![0];
    expect(args.targetUserId).toBe(7);
    expect(args.newPassword).toBe('strong-pass-1');
    expect(args.adminPasswordConfirmation).toBe('admin-confirm-1');
  });

  it('dispatches the correct query when filters are applied', async () => {
    vi.mocked(listAdminUsers).mockResolvedValue(makeResponse([]));

    renderPage();
    await waitFor(() => expect(listAdminUsers).toHaveBeenCalledTimes(1));

    await userEvent.type(screen.getByLabelText('E-mail'), 'alpha');
    await userEvent.selectOptions(
      screen.getByLabelText('Perfil'),
      'INVESTIGATOR',
    );
    await userEvent.click(
      screen.getByRole('button', { name: 'Aplicar filtros' }),
    );

    await waitFor(() => expect(listAdminUsers).toHaveBeenCalledTimes(2));
    const lastCall = vi.mocked(listAdminUsers).mock.calls[1]![0];
    expect(lastCall.email).toBe('alpha');
    expect(lastCall.role).toBe('INVESTIGATOR');
    expect(lastCall.page).toBe(1);
  });

  it('shows the error alert when listAdminUsers rejects', async () => {
    vi.mocked(listAdminUsers).mockRejectedValueOnce(new Error('boom'));

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Erro ao carregar')).toBeInTheDocument();
    });
    expect(
      screen.getByText(/Não foi possível carregar a lista de usuários/),
    ).toBeInTheDocument();
  });
});
