import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';

import { listDossiers } from '../api/dossiers';
import type {
  DossierListQuery,
  DossierListResponse,
  DossierSortDirection,
  DossierStatus,
} from '../api/types';
import {
  Alert,
  Button,
  Card,
  FormField,
  Input,
} from '../design-system/components';
import { useFilterQueryParams } from '../lib/useFilterQueryParams';
import { dossierStatusLabel, formatDateTimePt } from './dossier-present';
import './dossiers-pages.css';

const PAGE_SIZE = 20;

interface DossierFilters extends Record<string, string | undefined> {
  date_from?: string;
  date_to?: string;
  inquiry_number?: string;
  search_terms?: string;
  text_search?: string;
  status?: string;
}

const defaultFilters: DossierFilters = {
  date_from: undefined,
  date_to: undefined,
  inquiry_number: undefined,
  search_terms: undefined,
  text_search: undefined,
  status: undefined,
};

function statusBadgeClass(status: DossierStatus): string {
  switch (status) {
    case 'completed':
      return 'dossiers-status dossiers-status--completed';
    case 'approved':
      return 'dossiers-status dossiers-status--approved';
    case 'in_progress':
      return 'dossiers-status dossiers-status--in_progress';
    case 'failed':
      return 'dossiers-status dossiers-status--failed';
    default: {
      const exhaustive: never = status;
      return exhaustive;
    }
  }
}

export function DossiersListPage() {
  const queryState = useFilterQueryParams<DossierFilters>({
    defaultFilters,
    defaultPageSize: PAGE_SIZE,
  });
  const { filters, page, pageSize, sortDirection } = queryState;

  const [draft, setDraft] = useState(() => ({
    dateFrom: filters.date_from ?? '',
    dateTo: filters.date_to ?? '',
    inquiryNumber: filters.inquiry_number ?? '',
    searchTerms: filters.search_terms ?? '',
    textSearch: filters.text_search ?? '',
    status: (filters.status ?? '') as DossierStatus | '',
  }));
  const [data, setData] = useState<DossierListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    void (async () => {
      setLoading(true);
      setError(null);
      try {
        const query: DossierListQuery = {
          page,
          pageSize,
          sortDirection,
          dateFrom: filters.date_from,
          dateTo: filters.date_to,
          inquiryNumber: filters.inquiry_number,
          searchTerms: filters.search_terms,
          textSearch: filters.text_search,
          status: (filters.status ?? '') as DossierStatus | '',
        };
        const response = await listDossiers(query);
        if (!cancelled) {
          setData(response);
        }
      } catch {
        if (!cancelled) {
          setError(
            'Não foi possível carregar os dossiês. Tente novamente em instantes.',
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
    filters.search_terms,
    filters.text_search,
    filters.status,
  ]);

  function handleApplyFilters() {
    queryState.setFilters({
      date_from: draft.dateFrom.trim() || undefined,
      date_to: draft.dateTo.trim() || undefined,
      inquiry_number: draft.inquiryNumber.trim() || undefined,
      search_terms: draft.searchTerms.trim() || undefined,
      text_search: draft.textSearch.trim() || undefined,
      status: draft.status || undefined,
    });
  }

  function handleClearFilters() {
    setDraft({
      dateFrom: '',
      dateTo: '',
      inquiryNumber: '',
      searchTerms: '',
      textSearch: '',
      status: '',
    });
    queryState.clearFilters();
  }

  function handleSortChange(next: DossierSortDirection) {
    queryState.setSortDirection(next);
  }

  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const activeFilters = Boolean(
    filters.date_from ||
    filters.date_to ||
    filters.inquiry_number ||
    filters.search_terms ||
    filters.text_search ||
    filters.status,
  );
  const emptyBecauseFilters = total === 0 && activeFilters;
  const emptyCatalog = total === 0 && !activeFilters;

  return (
    <main className="dossiers-shell">
      <header className="dossiers-nav__brand">
        <p className="dossiers-nav__eyebrow">Difraudes · CORF / PCDF</p>
        <h1 className="dossiers-nav__title">Dossiês gerados</h1>
      </header>

      <Card>
        <section aria-labelledby="dossiers-filters-heading">
          <h2 id="dossiers-filters-heading" className="sr-only">
            Filtros e ordenação
          </h2>
          <div className="dossiers-filters">
            <FormField label="Data inicial" htmlFor="filter-date-from">
              <Input
                id="filter-date-from"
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
                      search_terms: draft.searchTerms.trim() || undefined,
                      text_search: draft.textSearch.trim() || undefined,
                      status: draft.status || undefined,
                    });
                  }
                }}
              />
            </FormField>
            <FormField label="Data final" htmlFor="filter-date-to">
              <Input
                id="filter-date-to"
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
                      search_terms: draft.searchTerms.trim() || undefined,
                      text_search: draft.textSearch.trim() || undefined,
                      status: draft.status || undefined,
                    });
                  }
                }}
              />
            </FormField>
            <FormField label="Número do inquérito" htmlFor="filter-inquiry">
              <Input
                id="filter-inquiry"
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
            <FormField label="Termos buscados" htmlFor="filter-terms">
              <Input
                id="filter-terms"
                value={draft.searchTerms}
                onChange={(event) =>
                  setDraft((d) => ({
                    ...d,
                    searchTerms: event.target.value,
                  }))
                }
                placeholder="Palavra nos termos da busca"
              />
            </FormField>
            <FormField label="Status" htmlFor="filter-status">
              <select
                id="filter-status"
                className="dossiers-select"
                value={draft.status}
                onChange={(event) =>
                  setDraft((d) => ({
                    ...d,
                    status: event.target.value as DossierStatus | '',
                  }))
                }
              >
                <option value="">Todos</option>
                <option value="completed">Concluído</option>
                <option value="approved">Aprovado</option>
                <option value="in_progress">Em andamento</option>
                <option value="failed">Falhou</option>
              </select>
            </FormField>
            <FormField label="Ordenar por data" htmlFor="filter-sort">
              <select
                id="filter-sort"
                className="dossiers-select"
                value={sortDirection}
                onChange={(event) =>
                  handleSortChange(event.target.value as DossierSortDirection)
                }
              >
                <option value="desc">Mais recentes primeiro</option>
                <option value="asc">Mais antigos primeiro</option>
              </select>
            </FormField>
            <div className="dossiers-filters__full">
              <FormField
                label="Busca textual (inquérito ou termos)"
                htmlFor="filter-text"
              >
                <Input
                  id="filter-text"
                  value={draft.textSearch}
                  onChange={(event) =>
                    setDraft((d) => ({
                      ...d,
                      textSearch: event.target.value,
                    }))
                  }
                  placeholder="Combina número do inquérito e termos utilizados"
                />
              </FormField>
            </div>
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
          <p className="dossiers-loading-line">Carregando dossiês...</p>
        ) : emptyCatalog ? (
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">Ainda não há dossiês</h2>
            <p className="dossiers-empty__body">
              Quando novas consultas forem concluídas, elas aparecerão nesta
              lista com hash de evidências e histórico de fontes.
            </p>
          </div>
        ) : emptyBecauseFilters ? (
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">
              Nenhum resultado para os filtros
            </h2>
            <p className="dossiers-empty__body">
              Ajuste o intervalo de datas, o número do inquérito ou limpe os
              filtros para visualizar novamente todo o acervo disponível para
              seu perfil.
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
                    <th scope="col">Termos utilizados</th>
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
                          {dossierStatusLabel(row.status)}
                        </span>
                      </td>
                      <td>{row.createdByAgentName}</td>
                      <td>
                        <Link
                          className="dossiers-nav__link"
                          to={`/dossiers/${row.id}`}
                        >
                          Detalhes
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="dossiers-pagination">
              <p className="dossiers-pagination__meta">
                Mostrando {data?.items.length ?? 0} de {total} dossiês · Página{' '}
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
