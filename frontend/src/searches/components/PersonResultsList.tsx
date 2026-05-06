import { useMemo, useState } from 'react';

import { Card } from '../../design-system/components';
import type { PersonResult } from '../../api/types';

import '../searches-pages.css';
import { PersonConfidenceBadge } from './PersonConfidenceBadge';

/**
 * Issue #56 — entities-extracted panel rendered on
 * :func:`SearchProgressPage` once the search reaches a terminal status.
 *
 * Filters + sort persist in the page's URL via the parent's
 * :func:`useFilterQueryParams` hook — but to keep this component
 * surface-agnostic (so it can mount on the dossier-detail page later
 * per #220 without dragging routing state through props), we expose
 * controlled props for ``minConfidence`` / ``sortDir`` and let the
 * parent own the URL binding. The component falls back to local state
 * when no controlled prop is provided.
 */

export interface PersonResultsListProps {
  persons: PersonResult[];
  /** Optional controlled state. When omitted the component owns it locally. */
  minConfidence?: number;
  onMinConfidenceChange?: (value: number) => void;
  sortDir?: 'asc' | 'desc';
  onSortDirChange?: (value: 'asc' | 'desc') => void;
}

const DEFAULT_MIN_CONFIDENCE = 0.0;
const DEFAULT_SORT_DIR: 'asc' | 'desc' = 'desc';

export function PersonResultsList({
  persons,
  minConfidence: minConfidenceProp,
  onMinConfidenceChange,
  sortDir: sortDirProp,
  onSortDirChange,
}: PersonResultsListProps) {
  const [localMin, setLocalMin] = useState(DEFAULT_MIN_CONFIDENCE);
  const [localSortDir, setLocalSortDir] = useState<'asc' | 'desc'>(DEFAULT_SORT_DIR);

  const minConfidence = minConfidenceProp ?? localMin;
  const sortDir = sortDirProp ?? localSortDir;

  function handleMinChange(value: number) {
    if (onMinConfidenceChange) {
      onMinConfidenceChange(value);
    } else {
      setLocalMin(value);
    }
  }
  function handleSortChange(value: 'asc' | 'desc') {
    if (onSortDirChange) {
      onSortDirChange(value);
    } else {
      setLocalSortDir(value);
    }
  }

  const filteredAndSorted = useMemo(() => {
    const filtered = persons.filter((p) => p.confidenceScore >= minConfidence);
    const sorted = [...filtered].sort((a, b) =>
      sortDir === 'asc'
        ? a.confidenceScore - b.confidenceScore
        : b.confidenceScore - a.confidenceScore,
    );
    return sorted;
  }, [persons, minConfidence, sortDir]);

  const totalLabel =
    minConfidence > 0
      ? `${filteredAndSorted.length} de ${persons.length}`
      : String(filteredAndSorted.length);

  // Round to 2 decimals for the readout — slider step is 0.05 so
  // floating-point arithmetic occasionally yields 0.30000000000000004.
  const minDisplay = minConfidence.toFixed(2);

  return (
    <Card>
      <h2 className="search-form__title" style={{ fontSize: 18 }}>
        Entidades extraídas ({totalLabel})
      </h2>

      <div className="persons-list__filter">
        <label className="persons-list__slider-label" htmlFor="persons-min-confidence">
          Confiança mínima
          <input
            id="persons-min-confidence"
            type="range"
            min="0"
            max="1"
            step="0.05"
            value={minConfidence}
            onChange={(e) => handleMinChange(Number(e.target.value))}
            aria-valuemin={0}
            aria-valuemax={1}
            aria-valuenow={minConfidence}
            aria-valuetext={minDisplay}
          />
          <span className="persons-list__slider-readout">{minDisplay}</span>
        </label>

        <label htmlFor="persons-sort-dir">
          Ordenar por
          <select
            id="persons-sort-dir"
            className="dossier-panel__select"
            value={sortDir}
            onChange={(e) => handleSortChange(e.target.value as 'asc' | 'desc')}
          >
            <option value="desc">Confiança ↓</option>
            <option value="asc">Confiança ↑</option>
          </select>
        </label>
      </div>

      {persons.length === 0 ? (
        <p className="scraper-status-card__count">
          Nenhuma entidade foi extraída para esta busca.
        </p>
      ) : filteredAndSorted.length === 0 ? (
        <p className="scraper-status-card__count">
          Nenhuma entidade acima de {minDisplay} de confiança.
        </p>
      ) : (
        <div className="persons-list">
          {filteredAndSorted.map((person) => (
            <Card key={person.id} className="persons-list__card">
              <div className="persons-list__card-header">
                <p className="persons-list__name">{person.fullName}</p>
                <PersonConfidenceBadge score={person.confidenceScore} />
              </div>
              {person.aliases.length > 0 ? (
                <p className="persons-list__line">
                  <span className="persons-list__line-label">aliases:</span>{' '}
                  {person.aliases.join(', ')}
                </p>
              ) : null}
              {person.emails.length > 0 ? (
                <p className="persons-list__line">
                  <span aria-hidden="true">✉</span> {person.emails.join(', ')}
                </p>
              ) : null}
              {person.phones.length > 0 ? (
                <p className="persons-list__line">
                  <span aria-hidden="true">☎</span> {person.phones.join(', ')}
                </p>
              ) : null}
              {person.addresses.length > 0 ? (
                <p className="persons-list__line">
                  <span aria-hidden="true">⌂</span> {person.addresses.join(' · ')}
                </p>
              ) : null}
              {person.sources.length > 0 ? (
                <p className="persons-list__line">
                  <span className="persons-list__line-label">Fontes:</span>{' '}
                  {person.sources.join(', ')}
                </p>
              ) : null}
            </Card>
          ))}
        </div>
      )}
    </Card>
  );
}
