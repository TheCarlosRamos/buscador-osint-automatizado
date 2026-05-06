import { Card } from '../../design-system/components';
import type { SearchResultsResponse } from '../../api/types';

import '../searches-pages.css';

export interface ResultsSummaryProps {
  data: SearchResultsResponse;
}

/**
 * Compact list of per-source counts plus the total — drives the
 * "Resumo dos resultados" panel rendered after the scrapers complete.
 * Failed sources are flagged inline so the user can choose to generate
 * the dossier despite a partial result, matching the lifecycle's
 * ``status='partial'`` semantics.
 */
export function ResultsSummary({ data }: ResultsSummaryProps) {
  return (
    <Card>
      <h2 className="search-form__title" style={{ fontSize: 18 }}>
        Resumo dos resultados
      </h2>
      <div className="results-summary">
        {data.sources.length === 0 ? (
          <p className="scraper-status-card__count">
            Nenhuma fonte respondeu para esta busca.
          </p>
        ) : (
          data.sources.map((source) => (
            <div key={source.name} className="results-summary__row">
              <span>
                {source.name}
                {source.status === 'failed' ? ' (falhou)' : ''}
                {source.status === 'pending' ? ' (pendente)' : ''}
              </span>
              <span>{source.resultCount}</span>
            </div>
          ))
        )}
        <div className="results-summary__row results-summary__total">
          <span>Total</span>
          <span>{data.totalResults}</span>
        </div>
      </div>
    </Card>
  );
}
