import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';

import { listSearches } from '../api/searches';
import type { SearchListResponse, SearchStatus } from '../api/types';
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

interface SearchFilters extends Record<string, string | undefined> {
  date_from?: string;
  date_to?: string;
  inquiry_number?: string;
  status?: string;
}

const defaultFilters: SearchFilters = {
  date_from: undefined,
  date_to: undefined,
  inquiry_number: undefined,
  status: undefined,
};

const defaultDraft = {
  dateFrom: '',
  dateTo: '',
  inquiryNumber: '',
  status: '' as SearchStatus | '',
};

function searchStatusLabel(status: SearchStatus): string {
  switch (status) {
    case 'running':
      return 'Em execução';
    case 'dispatched':
      return 'Despachada';
    case 'completed':
    case 'approved':
      return 'Concluída';
    case 'partial':
      return 'Parcial';
    case 'failed':
      return 'Falhou';
    default: {
      const exhaustive: never = status;
      return exhaustive;
    }
  }
}

function statusBadgeClass(status: SearchStatus): string {
  // Reuses the dossier-status palette — completed → green, running →
  // amber, failed → red. The intermediate states (dispatched / partial)
  // map to the in_progress hue.
  switch (status) {
    case 'completed':
    case 'approved':
      return 'dossiers-status dossiers-status--completed';
    case 'failed':
      return 'dossiers-status dossiers-status--failed';
    case 'running':
    case 'dispatched':
    case 'partial':
      return 'dossiers-status dossiers-status--in_progress';
    default: {
      const exhaustive: never = status;
      return exhaustive;
    }
  }
}

export function MinhasBuscasPage() {
  const queryState = useFilterQueryParams<SearchFilters>({
    defaultFilters,
    defaultPageSize: PAGE_SIZE,
  });
  const { filters, page, pageSize, sortDirection } = queryState;

  const [draft, setDraft] = useState(() => ({
    dateFrom: filters.date_from ?? '',
    dateTo: filters.date_to ?? '',
    inquiryNumber: filters.inquiry_number ?? '',
    status: (filters.status ?? '') as SearchStatus | '',
  }));
  const [data, setData] = useState<SearchListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    void (async () => {
      setLoading(true);
      setError(null);
      try {
        const response = await listSearches({
          page,
          pageSize,
          sortDirection,
          dateFrom: filters.date_from,
          dateTo: filters.date_to,
          inquiryNumber: filters.inquiry_number,
          status: (filters.status ?? '') as SearchStatus | '',
        });
        if (!cancelled) {
          setData(response);
        }
      } catch {
        if (!cancelled) {
          setError(
            'Não foi possível carregar suas buscas. Tente novamente em instantes.',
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
    filters.inquiry_number,
    filters.status,
  ]);

  function handleApplyFilters() {
    queryState.setFilters({
      date_from: draft.dateFrom.trim() || undefined,
      date_to: draft.dateTo.trim() || undefined,
      inquiry_number: draft.inquiryNumber.trim() || undefined,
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
    filters.date_from ||
    filters.date_to ||
    filters.inquiry_number ||
    filters.status,
  );
  const emptyBecauseFilters = total === 0 && activeFilters;
  const emptyCatalog = total === 0 && !activeFilters;

  return (
    <main className="dossiers-shell">
      <header className="dossiers-nav">
        <div className="dossiers-nav__brand">
          <p className="dossiers-nav__eyebrow">Difraudes · CORF / PCDF</p>
          <h1 className="dossiers-nav__title">Minhas buscas</h1>
        </div>
        <div className="dossiers-nav__actions">
          <Link to="/searches/new">
            <Button type="button" variant="gold">
              + Nova busca
            </Button>
          </Link>
        </div>
      </header>

      <Card>
        <section aria-labelledby="searches-filters-heading">
          <h2 id="searches-filters-heading" className="sr-only">
            Filtros e ordenação
          </h2>
          <div className="dossiers-filters">
            <FormField label="Data inicial" htmlFor="filter-search-date-from">
              <Input
                id="filter-search-date-from"
                type="date"
                value={draft.dateFrom}
                onChange={(event) => {
                  const val = event.target.value;
                  setDraft((d) => ({ ...d, dateFrom: val }));
                  if (val) {
                    queryState.setFilters({
                      date_from: val,
                      date_to: draft.dateTo.trim() || undefined,
                      inquiry_number: draft.inquiryNumber.trim() || undefined,
                      status: draft.status || undefined,
                    });
                  }
                }}
              />
            </FormField>
            <FormField label="Data final" htmlFor="filter-search-date-to">
              <Input
                id="filter-search-date-to"
                type="date"
                value={draft.dateTo}
                onChange={(event) => {
                  const val = event.target.value;
                  setDraft((d) => ({ ...d, dateTo: val }));
                  if (val) {
                    queryState.setFilters({
                      date_from: draft.dateFrom.trim() || undefined,
                      date_to: val,
                      inquiry_number: draft.inquiryNumber.trim() || undefined,
                      status: draft.status || undefined,
                    });
                  }
                }}
              />
            </FormField>
            <FormField
              label="Número do inquérito"
              htmlFor="filter-search-inquiry"
            >
              <Input
                id="filter-search-inquiry"
                value={draft.inquiryNumber}
                onChange={(event) =>
                  setDraft((d) => ({
                    ...d,
                    inquiryNumber: event.target.value,
                  }))
                }
                placeholder="Ex.: PCDF/2026/INQ-1201"
                mono
              />
            </FormField>
            <FormField label="Status" htmlFor="filter-search-status">
              <select
                id="filter-search-status"
                className="dossiers-select"
                value={draft.status}
                onChange={(event) =>
                  setDraft((d) => ({
                    ...d,
                    status: event.target.value as SearchStatus | '',
                  }))
                }
              >
                <option value="">Todos</option>
                <option value="running">Em execução</option>
                <option value="dispatched">Despachada</option>
                <option value="completed">Concluída</option>
                <option value="partial">Parcial</option>
                <option value="failed">Falhou</option>
              </select>
            </FormField>
            <FormField label="Ordenar por data" htmlFor="filter-search-sort">
              <select
                id="filter-search-sort"
                className="dossiers-select"
                value={sortDirection}
                onChange={(event) =>
                  queryState.setSortDirection(
                    event.target.value as 'asc' | 'desc',
                  )
                }
              >
                <option value="desc">Mais recentes primeiro</option>
                <option value="asc">Mais antigas primeiro</option>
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
          <p className="dossiers-loading-line">Carregando buscas...</p>
        ) : emptyCatalog ? (
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">Você ainda não tem buscas</h2>
            <p className="dossiers-empty__body">
              Quando uma nova busca for despachada, ela aparecerá aqui com seu
              status e link para o dossiê (quando gerado).
            </p>
          </div>
        ) : emptyBecauseFilters ? (
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">
              Nenhum resultado para os filtros
            </h2>
            <p className="dossiers-empty__body">
              Ajuste o intervalo de datas, o número do inquérito ou limpe os
              filtros para ver suas buscas novamente.
            </p>
          </div>
        ) : (
          <>
            <div className="dossiers-table-wrap">
              <table className="dossiers-table">
                <thead>
                  <tr>
                    <th scope="col">Criada em</th>
                    <th scope="col">Inquérito</th>
                    <th scope="col">Termos buscados</th>
                    <th scope="col">Status</th>
                    <th scope="col">Agente</th>
                    <th scope="col"> </th>
                  </tr>
                </thead>
                <tbody>
                  {data?.items.map((row) => (
                    <tr key={row.id}>
                      <td>{formatDateTimePt(row.createdAt)}</td>
                      <td className="dossiers-table__mono">
                        {row.inquiryNumber}
                      </td>
                      <td className="dossiers-table__terms">
                        {row.searchTerms.join(', ')}
                      </td>
                      <td>
                        <span className={statusBadgeClass(row.status)}>
                          {searchStatusLabel(row.status)}
                        </span>
                      </td>
                      <td>{row.createdByAgentName}</td>
                      <td>
                        <Link
                          className="dossiers-nav__link"
                          to={`/searches/${row.id}`}
                        >
                          Acompanhar
                        </Link>
                        {row.dossierId !== null ? (
                          <>
                            {' · '}
                            <Link
                              className="dossiers-nav__link"
                              to={`/dossiers/${row.dossierId}`}
                            >
                              Ver dossiê
                            </Link>
                          </>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="dossiers-pagination">
              <p className="dossiers-pagination__meta">
                Mostrando {data?.items.length ?? 0} de {total} buscas · Página{' '}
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
    </main>
  );
}
