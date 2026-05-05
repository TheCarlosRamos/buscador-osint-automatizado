import { useCallback, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';

/**
 * Generic URL-backed filter state. Used by the four list pages added in
 * issues #176-#179 so a deep-link reproduces the exact filter set the
 * agent had open. The dossier list is intentionally **not** migrated in
 * this PR — see follow-up issue.
 *
 * Shape contract:
 * - ``filters``: a record of optional string filters (anything the user
 *   types into the form). ``''`` and ``undefined`` are equivalent and
 *   both drop the param from the URL.
 * - ``page``: 1-indexed; written as ``?page=N``. ``page=1`` is omitted.
 * - ``pageSize``: written as ``?page_size=N`` only when it differs from
 *   the caller's default (avoids URL noise).
 * - ``sortDirection``: ``'asc' | 'desc'``; only the non-default value
 *   lands in the URL.
 *
 * Filter changes reset ``page`` to 1 — matches what the dossier list
 * does in React state today.
 */
export type FilterRecord = Record<string, string | undefined>;

export interface UseFilterQueryParamsOptions<F extends FilterRecord> {
  defaultFilters: F;
  defaultPageSize?: number;
  defaultSortDirection?: 'asc' | 'desc';
}

export interface FilterQueryState<F extends FilterRecord> {
  filters: F;
  page: number;
  pageSize: number;
  sortDirection: 'asc' | 'desc';
}

export interface FilterQueryActions<F extends FilterRecord> {
  setFilters: (next: Partial<F>) => void;
  clearFilters: () => void;
  setPage: (page: number) => void;
  setSortDirection: (direction: 'asc' | 'desc') => void;
}

export function useFilterQueryParams<F extends FilterRecord>(
  options: UseFilterQueryParamsOptions<F>,
): FilterQueryState<F> & FilterQueryActions<F> {
  const {
    defaultFilters,
    defaultPageSize = 20,
    defaultSortDirection = 'desc',
  } = options;
  const [searchParams, setSearchParams] = useSearchParams();

  const filters = useMemo(() => {
    const next: FilterRecord = {};
    for (const key of Object.keys(defaultFilters)) {
      const value = searchParams.get(key);
      // Keys come from the caller's static ``defaultFilters`` record,
      // not user input — eslint can't see that and flags the index
      // assignment as a generic object-injection sink.
      // eslint-disable-next-line security/detect-object-injection
      next[key] = value && value !== '' ? value : undefined;
    }
    return next as F;
  }, [searchParams, defaultFilters]);

  const page = useMemo(() => {
    const raw = searchParams.get('page');
    const parsed = raw ? Number.parseInt(raw, 10) : 1;
    return Number.isFinite(parsed) && parsed >= 1 ? parsed : 1;
  }, [searchParams]);

  const pageSize = useMemo(() => {
    const raw = searchParams.get('page_size');
    const parsed = raw ? Number.parseInt(raw, 10) : defaultPageSize;
    return Number.isFinite(parsed) && parsed >= 1 ? parsed : defaultPageSize;
  }, [searchParams, defaultPageSize]);

  const sortDirection = useMemo<'asc' | 'desc'>(() => {
    const raw = searchParams.get('sort_direction');
    return raw === 'asc' || raw === 'desc' ? raw : defaultSortDirection;
  }, [searchParams, defaultSortDirection]);

  const writeParams = useCallback(
    (mutator: (params: URLSearchParams) => void) => {
      setSearchParams((previous) => {
        const next = new URLSearchParams(previous);
        mutator(next);
        return next;
      });
    },
    [setSearchParams],
  );

  const setFilters = useCallback(
    (incoming: Partial<F>) => {
      writeParams((next) => {
        for (const [key, value] of Object.entries(incoming)) {
          if (value === undefined || value === '') {
            next.delete(key);
          } else {
            next.set(key, value);
          }
        }
        // Filter changes always reset to the first page so the agent
        // doesn't end up on an empty page N of a now-shorter result set.
        next.delete('page');
      });
    },
    [writeParams],
  );

  const clearFilters = useCallback(() => {
    writeParams((next) => {
      for (const key of Object.keys(defaultFilters)) {
        next.delete(key);
      }
      next.delete('page');
    });
  }, [writeParams, defaultFilters]);

  const setPage = useCallback(
    (nextPage: number) => {
      writeParams((next) => {
        if (nextPage <= 1) {
          next.delete('page');
        } else {
          next.set('page', String(nextPage));
        }
      });
    },
    [writeParams],
  );

  const setSortDirection = useCallback(
    (direction: 'asc' | 'desc') => {
      writeParams((next) => {
        if (direction === defaultSortDirection) {
          next.delete('sort_direction');
        } else {
          next.set('sort_direction', direction);
        }
        next.delete('page');
      });
    },
    [writeParams, defaultSortDirection],
  );

  return {
    filters,
    page,
    pageSize,
    sortDirection,
    setFilters,
    clearFilters,
    setPage,
    setSortDirection,
  };
}
