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
import { useInactivityTimeout } from '../auth/use-inactivity-timeout';
import { dossierStatusLabel, formatDateTimePt } from './dossier-present';
import './dossiers-pages.css';

const PAGE_SIZE = 20;

const defaultDraft = {
  dateFrom: '',
  dateTo: '',
  inquiryNumber: '',
  searchTerms: '',
  textSearch: '',
  status: '' as DossierStatus | '',
};

function queryHasActiveFilters(query: DossierListQuery): boolean {
  return Boolean(
    query.dateFrom ||
    query.dateTo ||
    query.inquiryNumber?.trim() ||
    query.searchTerms?.trim() ||
    query.textSearch?.trim() ||
    query.status,
  );
}

function statusBadgeClass(status: DossierStatus): string {
  switch (status) {
    case 'completed':
      return 'dossiers-status dossiers-status--completed';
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
  useInactivityTimeout();
  const [draft, setDraft] = useState(defaultDraft);
  const [query, setQuery] = useState<DossierListQuery>({
    page: 1,
    pageSize: PAGE_SIZE,
    sortDirection: 'desc',
  });
  const [data, setData] = useState<DossierListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    void (async () => {
      setLoading(true);
      setError(null);
      try {
        const response = await listDossiers(query);
        if (!cancelled) {
          setData(response);
        }
      } catch {
        if (!cancelled) {
          setError(
            'Nao foi possivel carregar os dossiês. Tente novamente em instantes.',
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
  }, [query]);

  function handleApplyFilters() {
    setQuery((previous) => ({
      ...previous,
      page: 1,
      dateFrom: draft.dateFrom.trim() || undefined,
      dateTo: draft.dateTo.trim() || undefined,
      inquiryNumber: draft.inquiryNumber.trim() || undefined,
      searchTerms: draft.searchTerms.trim() || undefined,
      textSearch: draft.textSearch.trim() || undefined,
      status: draft.status,
    }));
  }

  function handleClearFilters() {
    setDraft(defaultDraft);
    setQuery((previous) => ({
      ...previous,
      page: 1,
      dateFrom: undefined,
      dateTo: undefined,
      inquiryNumber: undefined,
      searchTerms: undefined,
      textSearch: undefined,
      status: '',
    }));
  }

  function handleSortChange(next: DossierSortDirection) {
    setQuery((previous) => ({
      ...previous,
      sortDirection: next,
      page: 1,
    }));
  }

  const total = data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const activeFilters = queryHasActiveFilters(query);
  const emptyBecauseFilters = total === 0 && activeFilters;
  const emptyCatalog = total === 0 && !activeFilters;

  return (
    <main className="dossiers-shell">
      <nav className="dossiers-nav" aria-label="Navegacao principal">
        <div className="dossiers-nav__brand">
          <p className="dossiers-nav__eyebrow">PCDF · OSINT · RF05</p>
          <h1 className="dossiers-nav__title">Dossiês gerados</h1>
        </div>
        <div className="dossiers-nav__actions">
          <Link className="dossiers-nav__link" to="/">
            Painel inicial
          </Link>
        </div>
      </nav>

      <Card>
        <section aria-labelledby="dossiers-filters-heading">
          <h2 id="dossiers-filters-heading" className="sr-only">
            Filtros e ordenacao
          </h2>
          <div className="dossiers-filters">
            <FormField label="Data inicial" htmlFor="filter-date-from">
              <Input
                id="filter-date-from"
                type="date"
                value={draft.dateFrom}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, dateFrom: event.target.value }))
                }
              />
            </FormField>
            <FormField label="Data final" htmlFor="filter-date-to">
              <Input
                id="filter-date-to"
                type="date"
                value={draft.dateTo}
                onChange={(event) =>
                  setDraft((d) => ({ ...d, dateTo: event.target.value }))
                }
              />
            </FormField>
            <FormField label="Numero do inquerito" htmlFor="filter-inquiry">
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
                <option value="in_progress">Em andamento</option>
                <option value="failed">Falhou</option>
              </select>
            </FormField>
            <FormField label="Ordenar por data" htmlFor="filter-sort">
              <select
                id="filter-sort"
                className="dossiers-select"
                value={query.sortDirection}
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
                label="Busca textual (inquerito ou termos)"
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
                  placeholder="Combina numero do inquerito e termos utilizados"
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
            <h2 className="dossiers-empty__title">Ainda nao ha dossiês</h2>
            <p className="dossiers-empty__body">
              Quando novas consultas forem concluídas, elas aparecerao nesta
              lista com hash de evidencias e historico de fontes.
            </p>
          </div>
        ) : emptyBecauseFilters ? (
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">
              Nenhum resultado para os filtros
            </h2>
            <p className="dossiers-empty__body">
              Ajuste o intervalo de datas, o numero do inquerito ou limpe os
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
                    <th scope="col">Inquerito</th>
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
                Mostrando {data?.items.length ?? 0} de {total} dossiês · Pagina{' '}
                {query.page} de {totalPages}
              </p>
              <div className="dossiers-pagination__buttons">
                <Button
                  variant="secondary"
                  size="sm"
                  type="button"
                  disabled={query.page <= 1 || loading}
                  onClick={() =>
                    setQuery((previous) => ({
                      ...previous,
                      page: Math.max(1, previous.page - 1),
                    }))
                  }
                >
                  Anterior
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  type="button"
                  disabled={query.page >= totalPages || loading}
                  onClick={() =>
                    setQuery((previous) => ({
                      ...previous,
                      page: Math.min(totalPages, previous.page + 1),
                    }))
                  }
                >
                  Proxima
                </Button>
              </div>
            </div>
          </>
        )}
      </Card>
    </main>
  );
}
