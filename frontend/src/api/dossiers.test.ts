import { describe, expect, it } from 'vitest';

import { MOCK_DOSSIER_DETAILS } from './mock-dossiers-data';
import { applyDossierListQuery } from './dossiers';

describe('applyDossierListQuery', () => {
  const sample = MOCK_DOSSIER_DETAILS;

  it('returns twenty items per page by default ordering', () => {
    const page1 = applyDossierListQuery(sample, {
      page: 1,
      pageSize: 20,
      sortDirection: 'desc',
    });

    expect(page1.items).toHaveLength(20);
    expect(page1.total).toBe(sample.length);
    expect(page1.page).toBe(1);

    const page2 = applyDossierListQuery(sample, {
      page: 2,
      pageSize: 20,
      sortDirection: 'desc',
    });

    expect(page2.items).toHaveLength(20);

    const page3 = applyDossierListQuery(sample, {
      page: 3,
      pageSize: 20,
      sortDirection: 'desc',
    });

    expect(page3.items).toHaveLength(sample.length - 40);
  });

  it('filters by textual search across inquiry number and terms', () => {
    const needle = sample[5].searchTerms[0];
    const filtered = applyDossierListQuery(sample, {
      page: 1,
      pageSize: 50,
      sortDirection: 'desc',
      textSearch: needle,
    });

    expect(filtered.total).toBeGreaterThan(0);
    expect(
      filtered.items.every(
        (row) =>
          row.inquiryNumber.toLowerCase().includes(needle.toLowerCase()) ||
          row.searchTerms.some((term) =>
            term.toLowerCase().includes(needle.toLowerCase()),
          ),
      ),
    ).toBe(true);
  });

  it('filters by dossier status', () => {
    const filtered = applyDossierListQuery(sample, {
      page: 1,
      pageSize: 100,
      sortDirection: 'desc',
      status: 'failed',
    });

    expect(filtered.total).toBeGreaterThan(0);
    expect(filtered.items.every((row) => row.status === 'failed')).toBe(true);
  });

  it('filters by dateFrom inclusive of the local-day start', () => {
    const reference = sample[0];
    const day = reference.createdAt.slice(0, 10); // YYYY-MM-DD

    const filtered = applyDossierListQuery(sample, {
      page: 1,
      pageSize: 100,
      sortDirection: 'desc',
      dateFrom: day,
    });

    expect(filtered.total).toBeGreaterThan(0);
    expect(
      filtered.items.every(
        (row) => row.createdAt.slice(0, 10) >= day,
      ),
    ).toBe(true);
  });

  it('filters by dateTo inclusive of the local-day end', () => {
    const reference = sample[sample.length - 1];
    const day = reference.createdAt.slice(0, 10);

    const filtered = applyDossierListQuery(sample, {
      page: 1,
      pageSize: 100,
      sortDirection: 'desc',
      dateTo: day,
    });

    expect(filtered.total).toBeGreaterThan(0);
    expect(
      filtered.items.every(
        (row) => row.createdAt.slice(0, 10) <= day,
      ),
    ).toBe(true);
  });

  it('filters by partial inquiryNumber match (case-insensitive)', () => {
    const fragment = sample[3].inquiryNumber.slice(0, 10).toLowerCase();

    const filtered = applyDossierListQuery(sample, {
      page: 1,
      pageSize: 100,
      sortDirection: 'desc',
      inquiryNumber: fragment.toUpperCase(),
    });

    expect(filtered.total).toBeGreaterThan(0);
    expect(
      filtered.items.every((row) =>
        row.inquiryNumber.toLowerCase().includes(fragment),
      ),
    ).toBe(true);
  });

  it('filters by searchTerms substring across the array', () => {
    const term = sample[7].searchTerms[0];

    const filtered = applyDossierListQuery(sample, {
      page: 1,
      pageSize: 100,
      sortDirection: 'desc',
      searchTerms: term,
    });

    expect(filtered.total).toBeGreaterThan(0);
    expect(
      filtered.items.every((row) =>
        row.searchTerms.some((t) =>
          t.toLowerCase().includes(term.toLowerCase()),
        ),
      ),
    ).toBe(true);
  });

  it('sorts ascending when sortDirection is asc', () => {
    const ascending = applyDossierListQuery(sample, {
      page: 1,
      pageSize: 100,
      sortDirection: 'asc',
    });

    const timestamps = ascending.items.map((row) =>
      new Date(row.createdAt).getTime(),
    );
    expect(timestamps).toEqual([...timestamps].sort((a, b) => a - b));
  });

  it('combines multiple filters (status + textSearch)', () => {
    const completedSample = sample.find((d) => d.status === 'completed');
    if (!completedSample) {
      throw new Error('expected at least one completed dossier in the mock catalog');
    }
    const fragment = completedSample.inquiryNumber.slice(0, 8);

    const filtered = applyDossierListQuery(sample, {
      page: 1,
      pageSize: 100,
      sortDirection: 'desc',
      status: 'completed',
      textSearch: fragment,
    });

    expect(filtered.total).toBeGreaterThan(0);
    expect(filtered.items.every((row) => row.status === 'completed')).toBe(
      true,
    );
    expect(
      filtered.items.every(
        (row) =>
          row.inquiryNumber.includes(fragment) ||
          row.searchTerms.some((t) =>
            t.toLowerCase().includes(fragment.toLowerCase()),
          ),
      ),
    ).toBe(true);
  });
});
