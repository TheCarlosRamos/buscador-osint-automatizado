import { Fragment, useEffect, useState } from 'react';

import { listAuditLogs, verifyAuditLogChain } from '../api/audit';
import type { AuditLogListResponse } from '../api/types';
import {
  Alert,
  Button,
  Card,
  FormField,
  Input,
} from '../design-system/components';
import { formatDateTimePt } from '../dossiers/dossier-present';
import '../dossiers/dossiers-pages.css';
import { useFilterQueryParams } from '../lib/useFilterQueryParams';

const PAGE_SIZE = 20;

interface AuditFilters extends Record<string, string | undefined> {
  action?: string;
  user_id?: string;
  target_table?: string;
  target_id?: string;
  date_from?: string;
  date_to?: string;
}

const defaultFilters: AuditFilters = {
  action: undefined,
  user_id: undefined,
  target_table: undefined,
  target_id: undefined,
  date_from: undefined,
  date_to: undefined,
};

const defaultDraft = {
  action: '',
  userId: '',
  targetTable: '',
  targetId: '',
  dateFrom: '',
  dateTo: '',
};

export function AuditLogPage() {
  const queryState = useFilterQueryParams<AuditFilters>({
    defaultFilters,
    defaultPageSize: PAGE_SIZE,
  });
  const { filters, page, pageSize } = queryState;

  const [draft, setDraft] = useState(() => ({
    action: filters.action ?? '',
    userId: filters.user_id ?? '',
    targetTable: filters.target_table ?? '',
    targetId: filters.target_id ?? '',
    dateFrom: filters.date_from ?? '',
    dateTo: filters.date_to ?? '',
  }));
  const [data, setData] = useState<AuditLogListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedRow, setExpandedRow] = useState<number | null>(null);
  const [chainVerifyLoading, setChainVerifyLoading] = useState(false);
  const [chainVerifyResult, setChainVerifyResult] = useState<{
    ok: boolean;
    message: string;
    rowsVerified: number;
  } | null>(null);
  const [chainVerifyError, setChainVerifyError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    void (async () => {
      setLoading(true);
      setError(null);
      try {
        const response = await listAuditLogs({
          page,
          pageSize,
          action: filters.action,
          userId: filters.user_id,
          targetTable: filters.target_table,
          targetId: filters.target_id,
          dateFrom: filters.date_from,
          dateTo: filters.date_to,
        });
        if (!cancelled) {
          setData(response);
        }
      } catch {
        if (!cancelled) {
          setError(
            'Não foi possível carregar a trilha de auditoria. Tente novamente em instantes.',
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
    filters.action,
    filters.user_id,
    filters.target_table,
    filters.target_id,
    filters.date_from,
    filters.date_to,
  ]);

  function handleApplyFilters() {
    queryState.setFilters({
      action: draft.action.trim() || undefined,
      user_id: draft.userId.trim() || undefined,
      target_table: draft.targetTable.trim() || undefined,
      target_id: draft.targetId.trim() || undefined,
      date_from: draft.dateFrom.trim() || undefined,
      date_to: draft.dateTo.trim() || undefined,
    });
    setExpandedRow(null);
    setChainVerifyResult(null);
    setChainVerifyError(null);
  }

  function handleClearFilters() {
    setDraft(defaultDraft);
    queryState.clearFilters();
    setExpandedRow(null);
    setChainVerifyResult(null);
    setChainVerifyError(null);
  }

  async function handleVerifyChain() {
    setChainVerifyLoading(true);
    setChainVerifyError(null);
    setChainVerifyResult(null);
    try {
      const dateFrom = filters.date_from?.trim()
        ? `${filters.date_from.trim()}T00:00:00.000Z`
        : undefined;
      const dateTo = filters.date_to?.trim()
        ? `${filters.date_to.trim()}T23:59:59.999Z`
        : undefined;
      const result = await verifyAuditLogChain({
        dateFrom,
        dateTo,
      });
      setChainVerifyResult({
        ok: result.isValid,
        message: result.message,
        rowsVerified: result.rowsVerified,
      });
    } catch {
      setChainVerifyError(
        'Não foi possível verificar a cadeia de hashes. Confirme sua sessão e tente de novo.',
      );
    } finally {
      setChainVerifyLoading(false);
    }
  }

  function toggleRow(id: number) {
    setExpandedRow((current) => (current === id ? null : id));
  }

  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const activeFilters = Boolean(
    filters.action ||
      filters.user_id ||
      filters.target_table ||
      filters.target_id ||
      filters.date_from ||
      filters.date_to,
  );
  const emptyBecauseFilters = total === 0 && activeFilters;
  const emptyCatalog = total === 0 && !activeFilters;

  return (
    <main className="dossiers-shell">
      <header className="dossiers-nav__brand">
        <p className="dossiers-nav__eyebrow">PCDF · OSINT · LGPD</p>
        <h1 className="dossiers-nav__title">Trilha de auditoria</h1>
        <p className="audit-log-subtitle">
          Registros imutáveis (partição mensal + trigger de bloqueio em nível
          de banco). Cada acesso a esta tela também é auditado.
        </p>
      </header>

      <Card>
        <section aria-labelledby="audit-filters-heading">
          <h2 id="audit-filters-heading" className="sr-only">
            Filtros
          </h2>
          <div className="dossiers-filters">
            <FormField label="Ação" htmlFor="filter-audit-action">
              <Input
                id="filter-audit-action"
                value={draft.action}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, action: event.target.value }))
                }
                placeholder="Ex.: dossier.create"
                mono
              />
            </FormField>
            <FormField label="ID do usuário" htmlFor="filter-audit-user-id">
              <Input
                id="filter-audit-user-id"
                value={draft.userId}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, userId: event.target.value }))
                }
                placeholder="Ex.: 42"
                mono
              />
            </FormField>
            <FormField label="Tabela alvo" htmlFor="filter-audit-table">
              <Input
                id="filter-audit-table"
                value={draft.targetTable}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, targetTable: event.target.value }))
                }
                placeholder="Ex.: dossiers"
                mono
              />
            </FormField>
            <FormField label="ID do alvo" htmlFor="filter-audit-target-id">
              <Input
                id="filter-audit-target-id"
                value={draft.targetId}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, targetId: event.target.value }))
                }
                placeholder="ID na tabela alvo"
                mono
              />
            </FormField>
            <FormField label="Data inicial" htmlFor="filter-audit-date-from">
              <Input
                id="filter-audit-date-from"
                type="date"
                value={draft.dateFrom}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, dateFrom: event.target.value }))
                }
              />
            </FormField>
            <FormField label="Data final" htmlFor="filter-audit-date-to">
              <Input
                id="filter-audit-date-to"
                type="date"
                value={draft.dateTo}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, dateTo: event.target.value }))
                }
              />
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

      <Card>
        <section aria-labelledby="audit-chain-verify-heading">
          <h2 id="audit-chain-verify-heading" className="sr-only">
            Verificação da cadeia de hashes
          </h2>
          <div className="dossiers-filters">
            <p className="audit-log-verify-intro">
              Valide criptograficamente os registros no banco para a janela
              selecionada (com ancoragem ao predecessor global). Opcional: use
              data inicial e final nos filtros antes de verificar.
            </p>
            <div className="dossiers-filters__actions">
              <Button
                type="button"
                variant="secondary"
                disabled={chainVerifyLoading}
                onClick={() => void handleVerifyChain()}
              >
                {chainVerifyLoading ? 'Verificando…' : 'Verificar cadeia SHA-256'}
              </Button>
            </div>
          </div>
          {chainVerifyError ? (
            <Alert tone="error" title="Verificação">
              {chainVerifyError}
            </Alert>
          ) : null}
          {chainVerifyResult ? (
            <Alert
              tone={chainVerifyResult.ok ? 'success' : 'error'}
              title={
                chainVerifyResult.ok
                  ? 'Cadeia íntegra'
                  : 'Cadeia inconsistente ou adulterada'
              }
            >
              <p className="audit-log-verify-message">{chainVerifyResult.message}</p>
              <p className="audit-log-verify-meta">
                Linhas analisadas: {chainVerifyResult.rowsVerified}
              </p>
            </Alert>
          ) : null}
        </section>
      </Card>

      {error ? (
        <Alert tone="error" title="Erro ao carregar">
          {error}
        </Alert>
      ) : null}

      <Card>
        {loading ? (
          <p className="dossiers-loading-line">Carregando registros...</p>
        ) : emptyCatalog ? (
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">
              Trilha vazia para o seu escopo
            </h2>
            <p className="dossiers-empty__body">
              Quando uma ação auditável for registrada para usuários do seu
              escopo, ela aparecerá aqui.
            </p>
          </div>
        ) : emptyBecauseFilters ? (
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">
              Nenhum resultado para os filtros
            </h2>
            <p className="dossiers-empty__body">
              Ajuste os filtros ou limpe-os para ver os registros novamente.
            </p>
          </div>
        ) : (
          <>
            <div className="dossiers-table-wrap">
              <table className="dossiers-table">
                <thead>
                  <tr>
                    <th scope="col">Quando</th>
                    <th scope="col">Usuário</th>
                    <th scope="col">Ação</th>
                    <th scope="col">Tabela alvo</th>
                    <th scope="col">ID alvo</th>
                    <th scope="col">IP</th>
                    <th scope="col">Integridade</th>
                    <th scope="col"> </th>
                  </tr>
                </thead>
                <tbody>
                  {data?.items.map((row) => (
                    <Fragment key={row.id}>
                      <tr>
                        <td>{formatDateTimePt(row.createdAt)}</td>
                        <td>
                          {row.userName ?? (
                            <span className="audit-log-actor-mono">
                              {row.actor}
                            </span>
                          )}
                        </td>
                        <td className="dossiers-table__mono">{row.action}</td>
                        <td>{row.targetTable ?? '—'}</td>
                        <td className="dossiers-table__mono">
                          {row.targetId ?? '—'}
                        </td>
                        <td className="dossiers-table__mono">
                          {row.sourceIp ?? '—'}
                        </td>
                        <td>
                          <span
                            className="audit-log-integrity"
                            title="Imutabilidade estrutural (partição + trigger). O hash SHA-256 por linha integra a cadeia global; use “Verificar cadeia” para validar a janela."
                          >
                            Imutável (DB)
                          </span>
                          <br />
                          <span
                            className="audit-log-hash-chain"
                            title={`Hash da cadeia (SHA-256): ${row.rowHash.slice(0, 16)}...`}
                          >
                            Hash: {row.rowHash.slice(0, 12)}
                          </span>
                        </td>
                        <td>
                          <Button
                            type="button"
                            variant="secondary"
                            size="sm"
                            onClick={() => toggleRow(row.id)}
                            aria-expanded={expandedRow === row.id}
                            aria-controls={`audit-log-details-${row.id}`}
                          >
                            {expandedRow === row.id ? 'Ocultar' : 'Detalhes'}
                          </Button>
                        </td>
                      </tr>
                      {expandedRow === row.id ? (
                        <tr
                          id={`audit-log-details-${row.id}`}
                          className="audit-log-details-row"
                        >
                          <td colSpan={8}>
                            <dl className="audit-log-details">
                              <dt>Actor</dt>
                              <dd className="dossiers-table__mono">
                                {row.actor}
                              </dd>
                              <dt>User-Agent</dt>
                              <dd className="dossiers-table__mono">
                                {row.userAgent ?? '—'}
                              </dd>
                              <dt>Payload</dt>
                              <dd>
                                <pre className="audit-log-payload">
                                  {JSON.stringify(row.payload, null, 2)}
                                </pre>
                              </dd>
                            </dl>
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="dossiers-pagination">
              <p className="dossiers-pagination__meta">
                Mostrando {data?.items.length ?? 0} de {total} registros ·
                Página {page} de {totalPages}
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
    </main>
  );
}
