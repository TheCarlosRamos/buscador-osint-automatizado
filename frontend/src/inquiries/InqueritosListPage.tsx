import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';

import { listInquiries } from '../api/inquiries';
import type { InquiryListResponse, InquiryStatus } from '../api/types';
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

interface InquiryFilters extends Record<string, string | undefined> {
  date_from?: string;
  date_to?: string;
  code?: string;
  status?: string;
}

const defaultFilters: InquiryFilters = {
  date_from: undefined,
  date_to: undefined,
  code: undefined,
  status: undefined,
};

const defaultDraft = {
  dateFrom: '',
  dateTo: '',
  code: '',
  status: '' as InquiryStatus | '',
};

function inquiryStatusLabel(status: InquiryStatus): string {
  switch (status) {
    case 'open':
      return 'Aberto';
    case 'closed':
      return 'Fechado';
    case 'suspended':
      return 'Suspenso';
    default: {
      const exhaustive: never = status;
      return exhaustive;
    }
  }
}

function statusBadgeClass(status: InquiryStatus): string {
  // Reuses the dossier-status palette so the look is consistent across
  // list pages: open → in-progress hue, closed → completed (green),
  // suspended → failed (red).
  switch (status) {
    case 'open':
      return 'dossiers-status dossiers-status--in_progress';
    case 'closed':
      return 'dossiers-status dossiers-status--completed';
    case 'suspended':
      return 'dossiers-status dossiers-status--failed';
    default: {
      const exhaustive: never = status;
      return exhaustive;
    }
  }
}

function formatDeadline(iso: string | null): string {
  if (!iso) {
    return '—';
  }
  // Parse as local date — backend writes a date-only ISO so we don't
  // want timezone shifting.
  const [year, month, day] = iso.split('-').map(Number);
  if (!year || !month || !day) {
    return iso;
  }
  return new Date(year, month - 1, day).toLocaleDateString('pt-BR');
}

export function InqueritosListPage() {
  const queryState = useFilterQueryParams<InquiryFilters>({
    defaultFilters,
    defaultPageSize: PAGE_SIZE,
  });
  const { filters, page, pageSize, sortDirection } = queryState;

  const [draft, setDraft] = useState(() => ({
    dateFrom: filters.date_from ?? '',
    dateTo: filters.date_to ?? '',
    code: filters.code ?? '',
    status: (filters.status ?? '') as InquiryStatus | '',
  }));
  const [data, setData] = useState<InquiryListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    void (async () => {
      setLoading(true);
      setError(null);
      try {
        const response = await listInquiries({
          page,
          pageSize,
          sortDirection,
          dateFrom: filters.date_from,
          dateTo: filters.date_to,
          code: filters.code,
          status: (filters.status ?? '') as InquiryStatus | '',
        });
        if (!cancelled) {
          setData(response);
        }
      } catch {
        if (!cancelled) {
          setError(
            'Não foi possível carregar os inquéritos. Tente novamente em instantes.',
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
    sortDirection,
    filters.date_from,
    filters.date_to,
    filters.code,
    filters.status,
  ]);

  function handleApplyFilters() {
    queryState.setFilters({
      date_from: draft.dateFrom.trim() || undefined,
      date_to: draft.dateTo.trim() || undefined,
      code: draft.code.trim() || undefined,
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
    filters.date_from || filters.date_to || filters.code || filters.status,
  );
  const emptyBecauseFilters = total === 0 && activeFilters;
  const emptyCatalog = total === 0 && !activeFilters;

  return (
    <main className="dossiers-shell">
      <header className="dossiers-nav__brand">
        <p className="dossiers-nav__eyebrow">Difraudes · CORF / PCDF</p>
        <h1 className="dossiers-nav__title">Inquéritos</h1>
      </header>

      <Card>
        <section aria-labelledby="inquiries-filters-heading">
          <h2 id="inquiries-filters-heading" className="sr-only">
            Filtros e ordenação
          </h2>
          <div className="dossiers-filters">
            <FormField label="Data inicial" htmlFor="filter-inquiry-date-from">
              <Input
                id="filter-inquiry-date-from"
                type="date"
                value={draft.dateFrom}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, dateFrom: event.target.value }))
                }
              />
            </FormField>
            <FormField label="Data final" htmlFor="filter-inquiry-date-to">
              <Input
                id="filter-inquiry-date-to"
                type="date"
                value={draft.dateTo}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, dateTo: event.target.value }))
                }
              />
            </FormField>
            <FormField
              label="Número do inquérito"
              htmlFor="filter-inquiry-code"
            >
              <Input
                id="filter-inquiry-code"
                value={draft.code}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, code: event.target.value }))
                }
                placeholder="Ex.: 0001-2026"
                mono
              />
            </FormField>
            <FormField label="Status" htmlFor="filter-inquiry-status">
              <select
                id="filter-inquiry-status"
                className="dossiers-select"
                value={draft.status}
                onChange={(event) =>
                  setDraft((d) => ({
                    ...d,
                    status: event.target.value as InquiryStatus | '',
                  }))
                }
              >
                <option value="">Todos</option>
                <option value="open">Aberto</option>
                <option value="closed">Fechado</option>
                <option value="suspended">Suspenso</option>
              </select>
            </FormField>
            <FormField label="Ordenar por data" htmlFor="filter-inquiry-sort">
              <select
                id="filter-inquiry-sort"
                className="dossiers-select"
                value={sortDirection}
                onChange={(event) =>
                  queryState.setSortDirection(
                    event.target.value as 'asc' | 'desc',
                  )
                }
              >
                <option value="desc">Mais recentes primeiro</option>
                <option value="asc">Mais antigos primeiro</option>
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
          <p className="dossiers-loading-line">Carregando inquéritos...</p>
        ) : emptyCatalog ? (
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">
              Você ainda não tem inquéritos
            </h2>
            <p className="dossiers-empty__body">
              Inquéritos são registrados automaticamente na primeira busca que
              faz referência a eles. Inicie uma nova busca para abrir um
              inquérito.
            </p>
          </div>
        ) : emptyBecauseFilters ? (
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">
              Nenhum resultado para os filtros
            </h2>
            <p className="dossiers-empty__body">
              Ajuste o intervalo de datas, o número do inquérito ou limpe os
              filtros para ver todos os inquéritos novamente.
            </p>
          </div>
        ) : (
          <>
            <div className="dossiers-table-wrap">
              <table className="dossiers-table">
                <thead>
                  <tr>
                    <th scope="col">Criado em</th>
                    <th scope="col">Inquérito</th>
                    <th scope="col">Status</th>
                    <th scope="col">Agente responsável</th>
                    <th scope="col">Prazo</th>
                    <th scope="col">Buscas</th>
                    <th scope="col"> </th>
                  </tr>
                </thead>
                <tbody>
                  {data?.items.map((row) => (
                    <tr key={row.id}>
                      <td>{formatDateTimePt(row.createdAt)}</td>
                      <td className="dossiers-table__mono">{row.code}</td>
                      <td>
                        <span className={statusBadgeClass(row.status)}>
                          {inquiryStatusLabel(row.status)}
                        </span>
                      </td>
                      <td>{row.responsibleAgentName ?? '—'}</td>
                      <td>{formatDeadline(row.deadline)}</td>
                      <td>{row.linkedSearchCount}</td>
                      <td>
                        <Link
                          className="dossiers-nav__link"
                          to={`/searches?inquiry_number=${encodeURIComponent(row.code)}`}
                        >
                          Ver buscas
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="dossiers-pagination">
              <p className="dossiers-pagination__meta">
                Mostrando {data?.items.length ?? 0} de {total} inquéritos ·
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
