import { Card } from '../../design-system/components';
import type { ScraperRunStatus, SearchWorkerStatus } from '../../api/types';

import '../searches-pages.css';

const STATUS_LABEL: Record<ScraperRunStatus, string> = {
  PENDING: 'Pendente',
  RUNNING: 'Em execução',
  SUCCESS: 'Sucesso',
  FAILURE: 'Falha',
};

export interface ScraperStatusCardProps {
  name: string;
  worker: SearchWorkerStatus;
}

/**
 * Per-scraper card on :func:`SearchProgressPage`. The status enum
 * mirrors the worker tier's Redis schema (``PENDING | RUNNING | SUCCESS
 * | FAILURE``) so SSE-driven and polling-driven sources render
 * identically. Result count appears on SUCCESS; error message appears
 * on FAILURE; both clear on RUNNING / PENDING.
 */
export function ScraperStatusCard({ name, worker }: ScraperStatusCardProps) {
  return (
    <Card>
      <div className="scraper-status-card">
        <p className="scraper-status-card__name">{name}</p>
        <span className="scraper-status-card__status" data-status={worker.status}>
          <span
            className={`scraper-status-card__dot scraper-status-card__dot--${worker.status}`}
            aria-hidden="true"
          />
          {STATUS_LABEL[worker.status]}
        </span>
        {worker.status === 'SUCCESS' && typeof worker.resultCount === 'number' ? (
          <p className="scraper-status-card__count">
            {worker.resultCount} {worker.resultCount === 1 ? 'resultado' : 'resultados'}
          </p>
        ) : null}
        {worker.status === 'FAILURE' && worker.error ? (
          <p className="scraper-status-card__error">Erro: {worker.error}</p>
        ) : null}
      </div>
    </Card>
  );
}
