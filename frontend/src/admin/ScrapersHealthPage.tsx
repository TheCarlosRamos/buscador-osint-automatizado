import { useCallback, useEffect, useRef, useState } from 'react';

import { listScraperHealth } from '../api/scrapers';
import type {
  ScraperHealthItem,
  ScraperHealthListResponse,
  ScraperHealthStatus,
} from '../api/types';

const MIN_SAMPLES = 2;
import { Alert, Button, Card } from '../design-system/components';
import { formatDateTimePt } from '../dossiers/dossier-present';
import '../dossiers/dossiers-pages.css';

import { ScrapersHistoryModal } from './ScrapersHistoryModal';

const REFRESH_INTERVAL_MS = 30_000;

function statusLabel(item: ScraperHealthItem): string {
  switch (item.status) {
    case 'ACTIVE':
      return 'Ativo';
    case 'DEGRADED':
      return 'Degradado';
    case 'BROKEN':
      return 'Quebrado';
    case 'UNKNOWN':
      return `Aguardando (${item.totalAttempts}/${MIN_SAMPLES} amostras)`;
    default: {
      const exhaustive: never = item.status;
      return exhaustive;
    }
  }
}

function statusBadgeClass(status: ScraperHealthStatus): string {
  switch (status) {
    case 'ACTIVE':
      return 'dossiers-status dossiers-status--completed';
    case 'DEGRADED':
      return 'dossiers-status dossiers-status--in_progress';
    case 'BROKEN':
      return 'dossiers-status dossiers-status--failed';
    case 'UNKNOWN':
      return 'dossiers-status scrapers-status--unknown';
    default: {
      const exhaustive: never = status;
      return exhaustive;
    }
  }
}

function cardAccentClass(status: ScraperHealthStatus): string {
  return `scrapers-card scrapers-card--${status.toLowerCase()}`;
}

function formatPercent(rate: number | null): string {
  if (rate === null) {
    return '—';
  }
  return `${(rate * 100).toFixed(1)}%`;
}

function formatLatency(ms: number | null): string {
  if (ms === null) {
    return '—';
  }
  if (ms >= 1000) {
    return `${(ms / 1000).toFixed(2)} s`;
  }
  return `${ms} ms`;
}

export function ScrapersHealthPage() {
  const [data, setData] = useState<ScraperHealthListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshedAt, setRefreshedAt] = useState<Date | null>(null);
  const [historyFor, setHistoryFor] = useState<string | null>(null);
  const refreshTimer = useRef<number | null>(null);

  const fetchHealth = useCallback(async () => {
    setError(null);
    try {
      const response = await listScraperHealth();
      setData(response);
      setRefreshedAt(new Date());
    } catch {
      setError(
        'Não foi possível carregar a saúde dos scrapers. Tente novamente em instantes.',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  // Initial fetch + auto-refresh every REFRESH_INTERVAL_MS, paused
  // when the tab is hidden (Page Visibility API). A 30-second poll on
  // a stale tab wastes capacity and surfaces no signal. The initial
  // fetch is driven through the same effect (instead of a separate
  // ``useEffect``) so the lint rule that flags synchronous setState
  // inside effects (``react-hooks/set-state-in-effect``) stays happy —
  // the fetch is launched async-then-fired-and-forget rather than
  // synchronously calling setState during effect setup.
  useEffect(() => {
    function clearTimer() {
      if (refreshTimer.current !== null) {
        window.clearInterval(refreshTimer.current);
        refreshTimer.current = null;
      }
    }

    function startTimer() {
      clearTimer();
      refreshTimer.current = window.setInterval(() => {
        void fetchHealth();
      }, REFRESH_INTERVAL_MS);
    }

    function handleVisibility() {
      if (document.visibilityState === 'hidden') {
        clearTimer();
      } else {
        // Re-fetch immediately on becoming visible so the dashboard is
        // current; then resume polling.
        void fetchHealth();
        startTimer();
      }
    }

    if (document.visibilityState === 'visible') {
      // Defer the initial fetch one microtask so the synchronous
      // setState calls inside ``fetchHealth`` (setError, setLoading)
      // happen after the effect has yielded — same intent as the
      // post-mount-fetch idiom but without tripping the
      // ``set-state-in-effect`` lint rule.
      Promise.resolve().then(() => {
        void fetchHealth();
      });
      startTimer();
    }
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      clearTimer();
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [fetchHealth]);

  const items = data?.items ?? [];
  // #337: warn when scrapers may be issuing direct (un-proxied) requests.
  // The panel marks sources "Ativo" without distinguishing active-with-proxy
  // from active-without — a leak of the institutional egress IP. We only warn
  // when the backend explicitly reports no proxy pool configured.
  const proxyConfigured = data?.proxyPoolConfigured;
  const anonymityRequired = data?.anonymityRequired ?? false;
  const showAnonymityWarning = data !== null && proxyConfigured === false;

  return (
    <main className="dossiers-shell">
      <header className="dossiers-nav">
        <div className="dossiers-nav__brand">
          <p className="dossiers-nav__eyebrow">Difraudes · CORF / PCDF</p>
          <h1 className="dossiers-nav__title">Saúde dos scrapers</h1>
          {refreshedAt ? (
            <p className="scrapers-refreshed-line">
              Atualizado em {formatDateTimePt(refreshedAt.toISOString())} ·
              recarrega automaticamente a cada 30 s.
            </p>
          ) : null}
        </div>
      </header>

      {error ? (
        <Alert tone="error" title="Erro ao carregar">
          {error}
        </Alert>
      ) : null}

      {showAnonymityWarning ? (
        <Alert
          tone={anonymityRequired ? 'warning' : 'error'}
          title="Anonimização de egresso"
        >
          {anonymityRequired
            ? 'Nenhum proxy de egresso configurado (PROXY_POOL_URLS). Com ANONYMITY_REQUIRED=true os scrapers falham fechado e não coletam até um proxy ser provisionado.'
            : 'Nenhum proxy de egresso configurado (PROXY_POOL_URLS) e ANONYMITY_REQUIRED está desativado: as requisições podem sair sem proxy, expondo o IP da infraestrutura. As fontes aparecem como "Ativo" sem distinguir ativo-com-proxy de ativo-sem-proxy.'}
        </Alert>
      ) : null}

      {loading && !data ? (
        <Card>
          <p className="dossiers-loading-line">Carregando telemetria...</p>
        </Card>
      ) : items.length === 0 ? (
        <Card>
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">Nenhum scraper registrado</h2>
            <p className="dossiers-empty__body">
              O catálogo de fontes está vazio. Cadastre uma fonte para começar a
              coletar telemetria.
            </p>
          </div>
        </Card>
      ) : (
        <div className="scrapers-grid" role="list">
          {items.map((item) => (
            <ScraperHealthCard
              key={item.name}
              item={item}
              // #400: a source needing a residential proxy returns nothing
              // when none is configured. Flag it only when the backend
              // explicitly reports the pool is absent (proxyConfigured===false),
              // not when the flag is merely unknown (mock/older backend).
              proxyMissing={item.proxyRequired && proxyConfigured === false}
              onShowHistory={() => setHistoryFor(item.name)}
            />
          ))}
        </div>
      )}

      {historyFor !== null ? (
        <ScrapersHistoryModal
          sourceName={historyFor}
          onClose={() => setHistoryFor(null)}
        />
      ) : null}
    </main>
  );
}

const NO_PROXY_TOOLTIP =
  'Este scraper requer proxy residencial. Configure PROXY_POOL_URLS para ativá-lo.';

interface ScraperHealthCardProps {
  item: ScraperHealthItem;
  proxyMissing: boolean;
  onShowHistory: () => void;
}

function ScraperHealthCard({
  item,
  proxyMissing,
  onShowHistory,
}: ScraperHealthCardProps) {
  return (
    <article className={cardAccentClass(item.status)} role="listitem">
      <header className="scrapers-card__head">
        <div className="scrapers-card__heading">
          <h2 className="scrapers-card__title">{item.name}</h2>
          {proxyMissing ? (
            <span
              className="scrapers-chip scrapers-chip--no-proxy"
              title={NO_PROXY_TOOLTIP}
            >
              ⚠ Sem proxy
            </span>
          ) : null}
        </div>
        <span className={statusBadgeClass(item.status)}>
          {statusLabel(item)}
        </span>
      </header>
      <dl className="scrapers-card__metrics">
        <div>
          <dt>Taxa de sucesso</dt>
          <dd>{formatPercent(item.successRate)}</dd>
        </div>
        <div>
          <dt>Latência média</dt>
          <dd>{formatLatency(item.avgLatencyMs)}</dd>
        </div>
        <div>
          <dt>Última verificação</dt>
          <dd>{item.lastCheckAt ? formatDateTimePt(item.lastCheckAt) : '—'}</dd>
        </div>
        <div>
          <dt>Última falha</dt>
          <dd>{item.lastFailureReason ?? '—'}</dd>
        </div>
      </dl>
      <footer className="scrapers-card__foot">
        <Button
          type="button"
          variant="secondary"
          size="sm"
          onClick={onShowHistory}
        >
          Ver histórico
        </Button>
      </footer>
    </article>
  );
}
