import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';

import {
  createAdminUser,
  listAdminUsers,
  resetAdminPassword,
  updateAdminUserStatus,
} from '../api/admin-users';
import type {
  AdminUserListItem,
  AdminUserListResponse,
  AdminUserStatus,
  UserRole,
} from '../api/types';
import {
  Alert,
  Button,
  Card,
  FormField,
  Input,
} from '../design-system/components';
import { formatDateTimePt } from '../dossiers/dossier-present';
import '../dossiers/dossiers-pages.css';
import { PasswordToggleIcon } from '../design-system/components/PasswordToggleIcon';
import { useFilterQueryParams } from '../lib/useFilterQueryParams';

const PAGE_SIZE = 20;

interface AdminFilters extends Record<string, string | undefined> {
  email?: string;
  name?: string;
  role?: string;
  status?: string;
}

const defaultFilters: AdminFilters = {
  email: undefined,
  name: undefined,
  role: undefined,
  status: undefined,
};

const defaultDraft = {
  email: '',
  name: '',
  role: '' as UserRole | '',
  status: '' as AdminUserStatus | '',
};

function statusLabel(status: AdminUserStatus): string {
  switch (status) {
    case 'active':
      return 'Ativo';
    case 'inactive':
      return 'Inativo';
    case 'suspended':
      return 'Suspenso';
    default: {
      const exhaustive: never = status;
      return exhaustive;
    }
  }
}

function statusBadgeClass(status: AdminUserStatus): string {
  switch (status) {
    case 'active':
      return 'dossiers-status dossiers-status--completed';
    case 'inactive':
      return 'dossiers-status dossiers-status--in_progress';
    case 'suspended':
      return 'dossiers-status dossiers-status--failed';
    default: {
      const exhaustive: never = status;
      return exhaustive;
    }
  }
}

interface ModalShellProps {
  title: string;
  onClose: () => void;
  children: ReactNode;
}

function ModalShell({ title, onClose, children }: ModalShellProps) {
  return (
    <div className="admin-modal-backdrop" role="presentation" onClick={onClose}>
      <div
        className="admin-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="admin-modal-title"
        onClick={(event) => event.stopPropagation()}
      >
        <header className="admin-modal__header">
          <h2 id="admin-modal-title" className="admin-modal__title">
            {title}
          </h2>
          <Button type="button" variant="secondary" size="sm" onClick={onClose}>
            Fechar
          </Button>
        </header>
        <div className="admin-modal__body">{children}</div>
      </div>
    </div>
  );
}

export function GerenciarUsuariosPage() {
  const queryState = useFilterQueryParams<AdminFilters>({
    defaultFilters,
    defaultPageSize: PAGE_SIZE,
  });
  const { filters, page, pageSize } = queryState;

  const [draft, setDraft] = useState(() => ({
    email: filters.email ?? '',
    name: filters.name ?? '',
    role: (filters.role ?? '') as UserRole | '',
    status: (filters.status ?? '') as AdminUserStatus | '',
  }));
  const [data, setData] = useState<AdminUserListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshTick, setRefreshTick] = useState(0);

  const [createOpen, setCreateOpen] = useState(false);
  const [statusEditing, setStatusEditing] = useState<AdminUserListItem | null>(
    null,
  );
  const [resetEditing, setResetEditing] = useState<AdminUserListItem | null>(
    null,
  );
  const [actionMessage, setActionMessage] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    void (async () => {
      setLoading(true);
      setError(null);
      try {
        const response = await listAdminUsers({
          page,
          pageSize,
          email: filters.email,
          name: filters.name,
          role: (filters.role ?? '') as UserRole | '',
          status: (filters.status ?? '') as AdminUserStatus | '',
        });
        if (!cancelled) {
          setData(response);
        }
      } catch {
        if (!cancelled) {
          setError(
            'Não foi possível carregar a lista de usuários. Tente novamente em instantes.',
          );
          setData(null);
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [
    page,
    pageSize,
    filters.email,
    filters.name,
    filters.role,
    filters.status,
    refreshTick,
  ]);

  function handleApplyFilters() {
    queryState.setFilters({
      email: draft.email.trim() || undefined,
      name: draft.name.trim() || undefined,
      role: draft.role || undefined,
      status: draft.status || undefined,
    });
  }

  function handleClearFilters() {
    setDraft(defaultDraft);
    queryState.clearFilters();
  }

  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const activeFilters = Boolean(
    filters.email || filters.name || filters.role || filters.status,
  );
  const emptyBecauseFilters = total === 0 && activeFilters;
  const emptyCatalog = total === 0 && !activeFilters;

  return (
    <main className="dossiers-shell">
      <header className="dossiers-nav">
        <div className="dossiers-nav__brand">
          <p className="dossiers-nav__eyebrow">Difraudes · CORF / PCDF</p>
          <h1 className="dossiers-nav__title">Gerenciar usuários</h1>
        </div>
        <div className="dossiers-nav__actions">
          <Button
            type="button"
            variant="primary"
            onClick={() => setCreateOpen(true)}
          >
            Criar usuário
          </Button>
        </div>
      </header>

      {actionMessage ? (
        <Alert tone="success" title="Ação concluída">
          {actionMessage}
        </Alert>
      ) : null}

      <Card>
        <section aria-labelledby="admin-filters-heading">
          <h2 id="admin-filters-heading" className="sr-only">
            Filtros
          </h2>
          <div className="dossiers-filters">
            <FormField label="E-mail" htmlFor="filter-admin-email">
              <Input
                id="filter-admin-email"
                value={draft.email}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, email: event.target.value }))
                }
                placeholder="Substring"
              />
            </FormField>
            <FormField label="Nome" htmlFor="filter-admin-name">
              <Input
                id="filter-admin-name"
                value={draft.name}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, name: event.target.value }))
                }
                placeholder="Substring"
              />
            </FormField>
            <FormField label="Perfil" htmlFor="filter-admin-role">
              <select
                id="filter-admin-role"
                className="dossiers-select"
                value={draft.role}
                onChange={(event) =>
                  setDraft((d) => ({
                    ...d,
                    role: event.target.value as UserRole | '',
                  }))
                }
              >
                <option value="">Todos</option>
                <option value="INVESTIGATOR">Investigador</option>
                <option value="SUPERVISOR">Supervisor</option>
                <option value="ADMINISTRATOR">Administrador</option>
              </select>
            </FormField>
            <FormField label="Status" htmlFor="filter-admin-status">
              <select
                id="filter-admin-status"
                className="dossiers-select"
                value={draft.status}
                onChange={(event) =>
                  setDraft((d) => ({
                    ...d,
                    status: event.target.value as AdminUserStatus | '',
                  }))
                }
              >
                <option value="">Todos</option>
                <option value="active">Ativo</option>
                <option value="inactive">Inativo</option>
                <option value="suspended">Suspenso</option>
              </select>
            </FormField>
            <div className="dossiers-filters__actions dossiers-filters__full">
              <Button
                type="button"
                variant="primary"
                onClick={handleApplyFilters}
              >
                Aplicar filtros
              </Button>
              <Button
                type="button"
                variant="secondary"
                onClick={handleClearFilters}
              >
                Limpar filtros
              </Button>
            </div>
          </div>
        </section>
      </Card>

      {error ? (
        <Alert tone="error" title="Erro ao carregar">
          {error}
        </Alert>
      ) : null}

      <Card>
        {loading ? (
          <p className="dossiers-loading-line">Carregando usuários...</p>
        ) : emptyCatalog ? (
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">Nenhum usuário cadastrado</h2>
            <p className="dossiers-empty__body">
              Use "Criar usuário" para adicionar a primeira conta.
            </p>
          </div>
        ) : emptyBecauseFilters ? (
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">
              Nenhum resultado para os filtros
            </h2>
            <p className="dossiers-empty__body">
              Ajuste os filtros ou limpe-os para ver os usuários novamente.
            </p>
          </div>
        ) : (
          <>
            <div className="dossiers-table-wrap">
              <table className="dossiers-table">
                <thead>
                  <tr>
                    <th scope="col">E-mail</th>
                    <th scope="col">Nome</th>
                    <th scope="col">Perfil</th>
                    <th scope="col">Status</th>
                    <th scope="col">Último login</th>
                    <th scope="col">Bloqueio</th>
                    <th scope="col">Ações</th>
                  </tr>
                </thead>
                <tbody>
                  {data?.items.map((row) => (
                    <tr key={row.id}>
                      <td className="dossiers-table__mono">{row.email}</td>
                      <td>{row.name}</td>
                      <td>{row.role}</td>
                      <td>
                        <span className={statusBadgeClass(row.status)}>
                          {statusLabel(row.status)}
                        </span>
                      </td>
                      <td>
                        {row.lastLoginAt
                          ? formatDateTimePt(row.lastLoginAt)
                          : '—'}
                      </td>
                      <td>
                        {row.lockedUntil
                          ? `Até ${formatDateTimePt(row.lockedUntil)}`
                          : `${row.failedLoginCount} falhas`}
                      </td>
                      <td>
                        <div className="admin-row-actions">
                          <Button
                            type="button"
                            variant="secondary"
                            size="sm"
                            onClick={() => setStatusEditing(row)}
                          >
                            Alterar status
                          </Button>
                          <Button
                            type="button"
                            variant="secondary"
                            size="sm"
                            onClick={() => setResetEditing(row)}
                          >
                            Resetar senha
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="dossiers-pagination">
              <p className="dossiers-pagination__meta">
                Mostrando {data?.items.length ?? 0} de {total} usuários · Página{' '}
                {page} de {totalPages}
              </p>
              <div className="dossiers-pagination__buttons">
                <Button
                  variant="secondary"
                  size="sm"
                  type="button"
                  disabled={page <= 1 || loading}
                  onClick={() => queryState.setPage(Math.max(1, page - 1))}
                >
                  Anterior
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  type="button"
                  disabled={page >= totalPages || loading}
                  onClick={() =>
                    queryState.setPage(Math.min(totalPages, page + 1))
                  }
                >
                  Próxima
                </Button>
              </div>
            </div>
          </>
        )}
      </Card>

      {createOpen ? (
        <CreateUserModal
          onClose={() => setCreateOpen(false)}
          onCreated={(name) => {
            setCreateOpen(false);
            setActionMessage(`Usuário "${name}" criado com sucesso.`);
            setRefreshTick((t) => t + 1);
          }}
        />
      ) : null}

      {statusEditing ? (
        <StatusModal
          target={statusEditing}
          onClose={() => setStatusEditing(null)}
          onApplied={(target, newStatus) => {
            setStatusEditing(null);
            setActionMessage(
              `Status de "${target.email}" alterado para ${statusLabel(newStatus)}.`,
            );
            setRefreshTick((t) => t + 1);
          }}
        />
      ) : null}

      {resetEditing ? (
        <ResetPasswordModal
          target={resetEditing}
          onClose={() => setResetEditing(null)}
          onApplied={(target) => {
            setResetEditing(null);
            setActionMessage(`Senha de "${target.email}" foi redefinida.`);
          }}
        />
      ) : null}
    </main>
  );
}

interface CreateUserModalProps {
  onClose: () => void;
  onCreated: (name: string) => void;
}

function CreateUserModal({ onClose, onCreated }: CreateUserModalProps) {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showCreatePassword, setShowCreatePassword] = useState(false);
  const [role, setRole] = useState<UserRole>('INVESTIGATOR');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit() {
    setError(null);
    setSubmitting(true);
    try {
      const created = await createAdminUser({
        name: name.trim(),
        email: email.trim(),
        plainPassword: password,
        role,
      });
      onCreated(created.name);
    } catch {
      setError(
        'Não foi possível criar o usuário. Verifique se o e-mail já não está em uso.',
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <ModalShell title="Criar usuário" onClose={onClose}>
      <div className="admin-modal__form">
        <FormField label="Nome" htmlFor="modal-create-name">
          <Input
            id="modal-create-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </FormField>
        <FormField label="E-mail" htmlFor="modal-create-email">
          <Input
            id="modal-create-email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </FormField>
        <FormField label="Senha inicial" htmlFor="modal-create-password">
          <div className="auth-password-field">
            <Input
              id="modal-create-password"
              type={showCreatePassword ? 'text' : 'password'}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
            <button
              type="button"
              className="auth-password-toggle"
              onClick={() => setShowCreatePassword((v) => !v)}
              aria-label={showCreatePassword ? 'Ocultar senha' : 'Mostrar senha'}
              tabIndex={-1}
            >
              <PasswordToggleIcon visible={showCreatePassword} />
            </button>
          </div>
        </FormField>
        <FormField label="Perfil" htmlFor="modal-create-role">
          <select
            id="modal-create-role"
            className="dossiers-select"
            value={role}
            onChange={(event) => setRole(event.target.value as UserRole)}
          >
            <option value="INVESTIGATOR">Investigador</option>
            <option value="SUPERVISOR">Supervisor</option>
            <option value="ADMINISTRATOR">Administrador</option>
          </select>
        </FormField>
        {error ? (
          <Alert tone="error" title="Erro">
            {error}
          </Alert>
        ) : null}
        <div className="admin-modal__actions">
          <Button
            type="button"
            variant="secondary"
            onClick={onClose}
            disabled={submitting}
          >
            Cancelar
          </Button>
          <Button
            type="button"
            variant="primary"
            onClick={handleSubmit}
            disabled={
              submitting || !name.trim() || !email.trim() || password.length < 8
            }
          >
            {submitting ? 'Criando...' : 'Criar'}
          </Button>
        </div>
      </div>
    </ModalShell>
  );
}

interface StatusModalProps {
  target: AdminUserListItem;
  onClose: () => void;
  onApplied: (target: AdminUserListItem, status: AdminUserStatus) => void;
}

function StatusModal({ target, onClose, onApplied }: StatusModalProps) {
  const [nextStatus, setNextStatus] = useState<AdminUserStatus>(target.status);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit() {
    setError(null);
    setSubmitting(true);
    try {
      await updateAdminUserStatus(target.id, { status: nextStatus });
      onApplied(target, nextStatus);
    } catch {
      setError('Não foi possível atualizar o status. Tente novamente.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <ModalShell title={`Alterar status — ${target.email}`} onClose={onClose}>
      <div className="admin-modal__form">
        <FormField label="Novo status" htmlFor="modal-status-value">
          <select
            id="modal-status-value"
            className="dossiers-select"
            value={nextStatus}
            onChange={(event) =>
              setNextStatus(event.target.value as AdminUserStatus)
            }
          >
            <option value="active">Ativo</option>
            <option value="inactive">Inativo</option>
            <option value="suspended">Suspenso</option>
          </select>
        </FormField>
        {error ? (
          <Alert tone="error" title="Erro">
            {error}
          </Alert>
        ) : null}
        <div className="admin-modal__actions">
          <Button
            type="button"
            variant="secondary"
            onClick={onClose}
            disabled={submitting}
          >
            Cancelar
          </Button>
          <Button
            type="button"
            variant="primary"
            onClick={handleSubmit}
            disabled={submitting || nextStatus === target.status}
          >
            {submitting ? 'Aplicando...' : 'Aplicar'}
          </Button>
        </div>
      </div>
    </ModalShell>
  );
}

interface ResetPasswordModalProps {
  target: AdminUserListItem;
  onClose: () => void;
  onApplied: (target: AdminUserListItem) => void;
}

function ResetPasswordModal({
  target,
  onClose,
  onApplied,
}: ResetPasswordModalProps) {
  const [newPassword, setNewPassword] = useState('');
  const [adminConfirmation, setAdminConfirmation] = useState('');
  const [showNewPwd, setShowNewPwd] = useState(false);
  const [showAdminPwd, setShowAdminPwd] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit() {
    setError(null);
    setSubmitting(true);
    try {
      await resetAdminPassword({
        targetUserId: target.id,
        newPassword,
        adminPasswordConfirmation: adminConfirmation,
      });
      onApplied(target);
    } catch {
      setError('Não foi possível resetar a senha. Verifique sua confirmação.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <ModalShell title={`Resetar senha — ${target.email}`} onClose={onClose}>
      <div className="admin-modal__form">
        <FormField
          label="Nova senha do alvo"
          htmlFor="modal-reset-new-password"
        >
          <div className="auth-password-field">
            <Input
              id="modal-reset-new-password"
              type={showNewPwd ? 'text' : 'password'}
              value={newPassword}
              onChange={(event) => setNewPassword(event.target.value)}
            />
            <button
              type="button"
              className="auth-password-toggle"
              onClick={() => setShowNewPwd((v) => !v)}
              aria-label={showNewPwd ? 'Ocultar senha' : 'Mostrar senha'}
              tabIndex={-1}
            >
              <PasswordToggleIcon visible={showNewPwd} />
            </button>
          </div>
        </FormField>
        <FormField
          label="Sua senha de administrador (confirmação)"
          htmlFor="modal-reset-admin-confirmation"
          helperText="Necessária para confirmar que é você executando a ação."
        >
          <div className="auth-password-field">
            <Input
              id="modal-reset-admin-confirmation"
              type={showAdminPwd ? 'text' : 'password'}
              value={adminConfirmation}
              onChange={(event) => setAdminConfirmation(event.target.value)}
            />
            <button
              type="button"
              className="auth-password-toggle"
              onClick={() => setShowAdminPwd((v) => !v)}
              aria-label={showAdminPwd ? 'Ocultar senha' : 'Mostrar senha'}
              tabIndex={-1}
            >
              <PasswordToggleIcon visible={showAdminPwd} />
            </button>
          </div>
        </FormField>
        {error ? (
          <Alert tone="error" title="Erro">
            {error}
          </Alert>
        ) : null}
        <div className="admin-modal__actions">
          <Button
            type="button"
            variant="secondary"
            onClick={onClose}
            disabled={submitting}
          >
            Cancelar
          </Button>
          <Button
            type="button"
            variant="primary"
            onClick={handleSubmit}
            disabled={
              submitting ||
              newPassword.length < 8 ||
              adminConfirmation.length === 0
            }
          >
            {submitting ? 'Resetando...' : 'Resetar senha'}
          </Button>
        </div>
      </div>
    </ModalShell>
  );
}
