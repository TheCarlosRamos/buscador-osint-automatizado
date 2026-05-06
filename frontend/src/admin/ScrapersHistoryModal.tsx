import { useEffect, useState } from 'react';

import { listScraperHealthHistory } from '../api/scrapers';
import type { ScraperHealthHistoryListResponse } from '../api/types';
import { Alert, Button } from '../design-system/components';
import { formatDateTimePt } from '../dossiers/dossier-present';

import { Sparkline } from './Sparkline';

const PAGE_SIZE = 20;

export interface ScrapersHistoryModalProps {
  sourceName: string;
  onClose: () => void;
}

/**
 * Per-source telemetry history viewer (#189).
 *
 * Reads :func:`listScraperHealthHistory` for the active page, renders two
 * stacked sparklines (success rate, latency), and a back-in-time paginator.
 * The chronological sample order from the API is latest-first, so we
 * reverse it for the chart axis (left = older, right = newer) — that's
 * what readers expect from a time-series.
 */
export function ScrapersHistoryModal({
  sourceName,
  onClose,
}: ScrapersHistoryModalProps) {
  const [page, setPage] = useState(1);
  const [data, setData] =
    useState<ScraperHealthHistoryListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // Defer the synchronous ``setLoading``/``setError`` calls one
    // microtask so we avoid the ``set-state-in-effect`` lint rule
    // (mirrors the idiom in :file:`ScrapersHealthPage.tsx`).
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) {
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const response = await listScraperHealthHistory({
          source: sourceName,
          page,
          pageSize: PAGE_SIZE,
        });
        if (!cancelled) {
          setData(response);
        }
      } catch {
        if (!cancelled) {
          setError(
            'Não foi possível carregar o histórico desta fonte. Tente novamente em instantes.',
          );
          setData(null);
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    });
    return () => {
      cancelled = true;
    };
  }, [sourceName, page]);

  const items = data?.items ?? [];
  // Reverse for the chart so older samples render on the left, newer on
  // the right. The list below the chart keeps the API order (latest first).
  const chronological = [...items].reverse();
  const successRates = chronological.map((it) => it.successRate);
  const latencies = chronological.map((it) =>
    it.avgLatencyMs === null ? null : it.avgLatencyMs,
  );
  const latencyMax = Math.max(
    1,
    ...latencies.filter((v): v is number => v !== null),
  );

  const total = data?.total ?? 0;
  const totalPages = total === 0 ? 1 : Math.ceil(total / PAGE_SIZE);

  return (
    <div
      className="admin-modal-backdrop"
      role="presentation"
      onClick={onClose}
    >
      <div
        className="admin-modal scrapers-history-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="scrapers-history-title"
        onClick={(event) => event.stopPropagation()}
      >
        <header className="admin-modal__header">
          <h2 id="scrapers-history-title" className="admin-modal__title">
            Histórico — {sourceName}
          </h2>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={onClose}
          >
            Fechar
          </Button>
        </header>
        <div className="admin-modal__body">
          {error ? (
            <Alert tone="error" title="Erro ao carregar">
              {error}
            </Alert>
          ) : null}

          {loading && !data ? (
            <p className="dossiers-loading-line">Carregando histórico...</p>
          ) : items.length === 0 ? (
            <p className="dossiers-loading-line">
              Sem amostras registradas para esta fonte ainda.
            </p>
          ) : (
            <>
              <section className="scrapers-history-chart">
                <header className="scrapers-history-chart__head">
                  <h3>Taxa de sucesso</h3>
                </header>
                <Sparkline
                  values={successRates}
                  width={480}
                  height={64}
                  yRange={[0, 1]}
                  ariaLabel={`Sparkline da taxa de sucesso de ${sourceName}`}
                />
              </section>

              <section className="scrapers-history-chart">
                <header className="scrapers-history-chart__head">
                  <h3>Latência média</h3>
                </header>
                <Sparkline
                  values={latencies}
                  width={480}
                  height={64}
                  yRange={[0, latencyMax]}
                  ariaLabel={`Sparkline da latência média de ${sourceName}`}
                />
              </section>

              <footer className="scrapers-history-paginator">
                <span>
                  Página {data?.page ?? 1} de {totalPages} · {total} amostras
                </span>
                <div className="scrapers-history-paginator__buttons">
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                  >
                    Anterior
                  </Button>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    disabled={page >= totalPages}
                    onClick={() => setPage((p) => p + 1)}
                  >
                    Próxima
                  </Button>
                </div>
              </footer>

              <table className="scrapers-history-table">
                <thead>
                  <tr>
                    <th scope="col">Amostrado em</th>
                    <th scope="col">Status</th>
                    <th scope="col">Sucesso</th>
                    <th scope="col">Latência</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((it) => (
                    <tr key={it.sampledAt}>
                      <td>{formatDateTimePt(it.sampledAt)}</td>
                      <td>{it.status}</td>
                      <td>
                        {it.successRate === null
                          ? '—'
                          : `${(it.successRate * 100).toFixed(1)}%`}
                      </td>
                      <td>
                        {it.avgLatencyMs === null
                          ? '—'
                          : it.avgLatencyMs >= 1000
                            ? `${(it.avgLatencyMs / 1000).toFixed(2)} s`
                            : `${it.avgLatencyMs} ms`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
