import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';

import { Alert, Card } from '../design-system/components';
import { getSearchResults, getSearchStatus } from '../api/searches';
import { getDossierStatusBySearchId } from '../api/dossiers';
import { ApiError } from '../api/errors';
import { apiRuntime } from '../api/runtime';
import type {
  DossierLifecycleStatusResponse,
  ScraperRunStatus,
  SearchEvent,
  SearchResultsResponse,
  SearchStatus,
  SearchWorkerStatus,
  SourceConsultStatus,
} from '../api/types';
import { useEventStream } from '../lib/useEventStream';

import './searches-pages.css';
import { DossierGenerationPanel } from './components/DossierGenerationPanel';
import { PersonResultsList } from './components/PersonResultsList';
import { ResultsSummary } from './components/ResultsSummary';
import { ScraperStatusCard } from './components/ScraperStatusCard';

const POLLING_INTERVAL_MS = 5_000;
const TERMINAL_STATUSES: ReadonlySet<SearchStatus> = new Set([
  'completed',
  'partial',
  'failed',
]);

type DossierUiState = 'idle' | 'pending' | 'draft' | 'final' | 'failed';

interface ProgressState {
  searchStatus: SearchStatus;
  scrapers: Record<string, SearchWorkerStatus>;
  dossierState: DossierUiState;
  dossier: DossierLifecycleStatusResponse | null;
  results: SearchResultsResponse | null;
  errorMessage: string | null;
}

const initialState: ProgressState = {
  searchStatus: 'running',
  scrapers: {},
  dossierState: 'idle',
  dossier: null,
  results: null,
  errorMessage: null,
};

function readScraperFromEventDetails(
  details: Record<string, unknown>,
): { name: string; resultCount?: number; error?: string } | null {
  const name = details.scraper ?? details.name;
  if (typeof name !== 'string') {
    return null;
  }
  const out: { name: string; resultCount?: number; error?: string } = { name };
  if (typeof details.resultCount === 'number') {
    out.resultCount = details.resultCount;
  } else if (typeof details.result_count === 'number') {
    out.resultCount = details.result_count;
  }
  if (typeof details.error === 'string') {
    out.error = details.error;
  }
  return out;
}

function applyEvent(prev: ProgressState, event: SearchEvent): ProgressState {
  switch (event.eventType) {
    case 'SCRAPER_STARTED': {
      const info = readScraperFromEventDetails(event.details);
      if (!info) return prev;
      return {
        ...prev,
        scrapers: { ...prev.scrapers, [info.name]: { status: 'RUNNING' } },
      };
    }
    case 'SCRAPER_COMPLETED': {
      const info = readScraperFromEventDetails(event.details);
      if (!info) return prev;
      return {
        ...prev,
        scrapers: {
          ...prev.scrapers,
          [info.name]: { status: 'SUCCESS', resultCount: info.resultCount },
        },
      };
    }
    case 'SCRAPER_FAILED': {
      const info = readScraperFromEventDetails(event.details);
      if (!info) return prev;
      return {
        ...prev,
        scrapers: {
          ...prev.scrapers,
          [info.name]: { status: 'FAILURE', error: info.error },
        },
      };
    }
    case 'SEARCH_COMPLETED':
      return {
        ...prev,
        searchStatus: event.details.partial === true ? 'partial' : 'completed',
      };
    case 'SEARCH_FAILED':
      return { ...prev, searchStatus: 'failed' };
    case 'DOSSIER_GENERATION_STARTED':
      return { ...prev, dossierState: 'draft' };
    case 'DOSSIER_GENERATION_COMPLETED':
      return { ...prev, dossierState: 'final' };
    case 'DOSSIER_GENERATION_FAILED': {
      if (prev.dossierState === 'final') {
        return prev;
      }
      const code =
        typeof event.details?.code === 'string' ? event.details.code : undefined;
      if (code === 'dossier_already_exists') {
        return prev;
      }
      return { ...prev, dossierState: 'failed' };
    }
    default:
      return prev;
  }
}

function mapScraperStatusToSourceStatus(
  status: ScraperRunStatus,
): SourceConsultStatus {
  switch (status) {
    case 'SUCCESS':
      return 'success';
    case 'FAILURE':
      return 'failed';
    case 'RUNNING':
      return 'pending';
    case 'PENDING':
      return 'pending';
  }
}

function withScraperSummaryFallback(
  results: SearchResultsResponse,
  scrapers: Record<string, SearchWorkerStatus>,
): SearchResultsResponse {
  if (results.sources.length > 0) {
    return results;
  }

  const sources = Object.entries(scrapers).map(([name, worker]) => ({
    name,
    resultCount: worker.resultCount ?? 0,
    status: mapScraperStatusToSourceStatus(worker.status),
  }));
  if (sources.length === 0) {
    return results;
  }

  return {
    ...results,
    sources,
    totalResults: sources.reduce((sum, source) => sum + source.resultCount, 0),
  };
}

/**
 * Issues #14 / #63 / #64 — investigator workflow's main page.
 *
 * Lifecycle:
 *
 * 1. Mount → fetch ``getSearchStatus`` to backfill the status badge and
 *    any per-scraper rows the (eventual) Redis schema produced before
 *    we connected.
 * 2. Subscribe to SSE via :func:`useEventStream`. Each event mutates the
 *    in-memory ``scrapers`` map and ``searchStatus`` via :func:`applyEvent`.
 * 3. If SSE drops to status='error', start a 5s polling timer on
 *    ``getSearchStatus`` so the page keeps refreshing while the stream
 *    recovers (the connection re-opens through React's effect cleanup
 *    when ``searchId`` or the URL changes).
 * 4. When ``searchStatus`` reaches a terminal value
 *    (completed | partial | failed), fetch ``getSearchResults`` once.
 * 5. Dossier generation is delegated to :func:`DossierGenerationPanel`;
 *    SSE ``DOSSIER_GENERATION_*`` events drive the panel's state.
 */
export function SearchProgressPage() {
  const params = useParams<{ searchId: string }>();
  const searchId = params.searchId ? Number(params.searchId) : Number.NaN;
  const [state, setState] = useState<ProgressState>(initialState);
  const stateRef = useRef(state);
  // Sync the ref via an effect so the polling fallback can read the
  // current searchStatus without having to wait for a re-render.
  useEffect(() => {
    stateRef.current = state;
  });

  // Stable SSE callback — :func:`useEventStream` keeps the connection
  // open for the lifetime of the effect; we don't want renders to
  // recycle it.
  const onEvent = useCallback((event: SearchEvent) => {
    setState((prev) => applyEvent(prev, event));
  }, []);

  const validSearchId =
    Number.isFinite(searchId) && searchId > 0 ? searchId : null;
  const sseUrl = useMemo(() => {
    if (validSearchId === null) return null;
    return `${apiRuntime.baseUrl}/events/stream?search_id=${validSearchId}`;
  }, [validSearchId]);

  const { status: streamStatus } = useEventStream({
    url: sseUrl,
    searchId: validSearchId,
    onEvent,
    enabled: validSearchId !== null,
  });

  // Backfill on mount.
  useEffect(() => {
    if (validSearchId === null) return;
    let cancelled = false;
    void (async () => {
      try {
        const status = await getSearchStatus(validSearchId);
        if (cancelled) return;
        setState((prev) => ({
          ...prev,
          searchStatus: status.status,
          // Merge: server-side workers (when populated by the worker
          // tier) win over the empty seed, but never overwrite a more
          // recent SSE event.
          scrapers: { ...status.workers, ...prev.scrapers },
        }));
      } catch (caught) {
        if (cancelled) return;
        const message =
          caught instanceof ApiError && caught.status === 404
            ? 'Busca não encontrada.'
            : caught instanceof ApiError && caught.status === 403
              ? 'Você não tem permissão para acompanhar esta busca.'
              : 'Não foi possível carregar o status da busca.';
        setState((prev) => ({ ...prev, errorMessage: message }));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [validSearchId]);

  // Polling fallback. Fires while SSE is in ``error`` state and the
  // search hasn't reached a terminal lifecycle.
  useEffect(() => {
    if (validSearchId === null) return;
    if (streamStatus !== 'error') return;
    if (TERMINAL_STATUSES.has(stateRef.current.searchStatus)) return;
    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const status = await getSearchStatus(validSearchId);
          setState((prev) => ({
            ...prev,
            searchStatus: status.status,
            scrapers: { ...status.workers, ...prev.scrapers },
          }));
          if (TERMINAL_STATUSES.has(status.status)) {
            window.clearInterval(timer);
          }
        } catch {
          // Keep the interval running; the next tick will retry.
        }
      })();
    }, POLLING_INTERVAL_MS);
    return () => {
      window.clearInterval(timer);
    };
  }, [streamStatus, validSearchId]);

  // Fetch results + dossier-status once we hit a terminal lifecycle.
  useEffect(() => {
    if (!TERMINAL_STATUSES.has(state.searchStatus)) return;
    if (state.results !== null) return;
    if (validSearchId === null) return;
    let cancelled = false;
    void (async () => {
      try {
        const [results, dossierStatus] = await Promise.all([
          getSearchResults(validSearchId),
          getDossierStatusBySearchId(validSearchId),
        ]);
        if (cancelled) return;
        setState((prev) => ({
          ...prev,
          results,
          dossier: dossierStatus,
          dossierState:
            dossierStatus.state === 'final'
              ? 'final'
              : dossierStatus.state === 'draft'
                ? 'draft'
                : prev.dossierState,
        }));
      } catch {
        // Results endpoint may transiently 409; we'll re-try when the
        // user hits the dossier generation button. Keep the page
        // responsive instead of erroring out.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [state.searchStatus, state.results, validSearchId]);

  // When the dossier reaches 'final' via SSE, we still need ``dossierId``
  // + sha256 from the lifecycle endpoint. Refresh once on transition.
  useEffect(() => {
    if (state.dossierState !== 'final') return;
    if (state.dossier?.state === 'final') return;
    if (validSearchId === null) return;
    let cancelled = false;
    void (async () => {
      try {
        const status = await getDossierStatusBySearchId(validSearchId);
        if (cancelled) return;
        setState((prev) => ({ ...prev, dossier: status }));
      } catch {
        // No-op; the panel renders an error if the user tries to download.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [state.dossierState, state.dossier?.state, validSearchId]);

  function handleDossierStarted() {
    setState((prev) => ({ ...prev, dossierState: 'pending' }));
  }

  function handleDossierStatusRefreshed(status: DossierLifecycleStatusResponse) {
    setState((prev) => ({
      ...prev,
      dossier: status,
      dossierState:
        status.state === 'final'
          ? 'final'
          : status.state === 'draft'
            ? 'draft'
            : status.state === 'pending'
              ? 'pending'
              : prev.dossierState,
    }));
  }

  if (validSearchId === null) {
    return (
      <main className="dossiers-shell">
        <Alert tone="error" title="ID inválido">
          O identificador da busca informado não é válido.
        </Alert>
      </main>
    );
  }

  const connectionLabel =
    streamStatus === 'open'
      ? { tone: 'open' as const, copy: 'SSE conectado' }
      : streamStatus === 'error'
        ? { tone: 'polling' as const, copy: 'Modo polling (5s)' }
        : streamStatus === 'connecting'
          ? { tone: 'polling' as const, copy: 'Conectando…' }
          : { tone: 'polling' as const, copy: 'Aguardando' };

  const statusLabel: Record<SearchStatus, string> = {
    running: 'Em execução',
    dispatched: 'Despachada',
    completed: 'Concluída',
    partial: 'Concluída (parcial)',
    failed: 'Falhou',
  };

  const orderedScrapers = Object.entries(state.scrapers).sort((a, b) => {
    const order: Record<ScraperRunStatus, number> = {
      RUNNING: 0,
      PENDING: 1,
      SUCCESS: 2,
      FAILURE: 3,
    };
    return order[a[1].status] - order[b[1].status];
  });
  const resultsForDisplay = state.results
    ? withScraperSummaryFallback(state.results, state.scrapers)
    : null;

  return (
    <main className="dossiers-shell">
      <header className="dossiers-nav__brand">
        <p className="dossiers-nav__eyebrow">Difraudes · CORF / PCDF</p>
        <h1 className="dossiers-nav__title">Busca #{validSearchId}</h1>
        <p className="search-progress__connection" aria-live="polite">
          <span
            className={`search-progress__connection-dot search-progress__connection-dot--${connectionLabel.tone}`}
            aria-hidden="true"
          />
          {connectionLabel.copy} · Status: {statusLabel[state.searchStatus]}
        </p>
        <p>
          <Link to="/searches" className="dossiers-nav__link">
            ← Voltar para minhas buscas
          </Link>
        </p>
      </header>

      {state.errorMessage ? (
        <Alert tone="error" title="Erro">
          {state.errorMessage}
        </Alert>
      ) : null}

      {streamStatus === 'error' &&
      !TERMINAL_STATUSES.has(state.searchStatus) ? (
        <Alert tone="info" title="Conexão em tempo real indisponível">
          Atualizando o status a cada {POLLING_INTERVAL_MS / 1000} segundos.
        </Alert>
      ) : null}

      <Card>
        <h2 className="search-form__title" style={{ fontSize: 18 }}>
          Coletas em andamento
        </h2>
        {orderedScrapers.length === 0 ? (
          <p className="scraper-status-card__count">
            Aguardando os scrapers iniciarem…
          </p>
        ) : (
          <div className="search-progress__cards">
            {orderedScrapers.map(([name, worker]) => (
              <ScraperStatusCard key={name} name={name} worker={worker} />
            ))}
          </div>
        )}
      </Card>

      {TERMINAL_STATUSES.has(state.searchStatus) && resultsForDisplay ? (
        <ResultsSummary data={resultsForDisplay} />
      ) : null}

      {TERMINAL_STATUSES.has(state.searchStatus) && resultsForDisplay ? (
        <PersonResultsList persons={resultsForDisplay.persons} />
      ) : null}

      {TERMINAL_STATUSES.has(state.searchStatus) ? (
        <DossierGenerationPanel
          searchId={validSearchId}
          state={state.dossierState}
          dossier={state.dossier}
          onGenerationStarted={handleDossierStarted}
          onStatusRefreshed={handleDossierStatusRefreshed}
        />
      ) : null}
    </main>
  );
}
