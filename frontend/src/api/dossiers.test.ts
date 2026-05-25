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
      filtered.items.every((row) => row.createdAt.slice(0, 10) >= day),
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
      filtered.items.every((row) => row.createdAt.slice(0, 10) <= day),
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
      throw new Error(
        'expected at least one completed dossier in the mock catalog',
      );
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

// Real-API path tests (issue #153). Use ``vi.mock`` of ``./client`` to
// stub ``apiClient.get`` rather than MSW (not in the dev deps). Each test
// flips ``apiRuntime.useMockApi`` to false so the real branch runs.
import { afterEach, beforeEach, vi } from 'vitest';

vi.mock('./client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn() },
}));

vi.mock('./runtime', () => ({
  apiRuntime: {
    useMockApi: false,
    mockEmptyDossiers: false,
    mockDelayMs: 0,
    baseUrl: '/api',
  },
}));

import { apiClient } from './client';
import { ApiError, DossierForbiddenError } from './errors';
import {
  getDossierById,
  getDossierVersionHistory,
  listDossiers,
  reviseDossier,
} from './dossiers';

describe('listDossiers — real backend path (#153)', () => {
  beforeEach(() => {
    vi.mocked(apiClient.get).mockReset();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it('maps the snake_case envelope and items to camelCase', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: {
        items: [
          {
            id: 1,
            search_id: 10,
            inquiry_number: 'INQ-2026-001',
            search_terms: ['12345678901'],
            status: 'completed',
            classification: 'PUBLIC',
            sha256: 'a'.repeat(64),
            size_bytes: 128,
            created_at: '2026-04-01T12:00:00Z',
            created_by_agent_name: 'Alice',
          },
        ],
        total: 42,
        page: 1,
        page_size: 20,
      },
    });

    const result = await listDossiers({
      page: 1,
      pageSize: 20,
      sortDirection: 'desc',
    });

    expect(result.total).toBe(42);
    expect(result.pageSize).toBe(20);
    expect(result.items).toEqual([
      {
        id: '1',
        createdAt: '2026-04-01T12:00:00Z',
        inquiryNumber: 'INQ-2026-001',
        searchTerms: ['12345678901'],
        status: 'completed',
        createdByAgentName: 'Alice',
      },
    ]);

    // Forwards filters as snake_case query params.
    const callArgs = vi.mocked(apiClient.get).mock.calls[0];
    expect(callArgs[0]).toBe('/dossiers');
    expect(callArgs[1]?.params).toMatchObject({
      page: 1,
      page_size: 20,
      sort_direction: 'desc',
    });
  });

  it('forwards optional filters as snake_case', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: { items: [], total: 0, page: 1, page_size: 20 },
    });

    await listDossiers({
      page: 1,
      pageSize: 20,
      sortDirection: 'asc',
      dateFrom: '2026-01-01',
      dateTo: '2026-04-01',
      inquiryNumber: 'INQ-2026',
      searchTerms: '12345',
      textSearch: 'silva',
      status: 'completed',
    });

    const callArgs = vi.mocked(apiClient.get).mock.calls[0];
    expect(callArgs[1]?.params).toMatchObject({
      page: 1,
      page_size: 20,
      sort_direction: 'asc',
      date_from: '2026-01-01',
      date_to: '2026-04-01',
      inquiry_number: 'INQ-2026',
      search_terms: '12345',
      text_search: 'silva',
      status: 'completed',
    });
  });
});

describe('getDossierById — real backend path (#153)', () => {
  beforeEach(() => {
    vi.mocked(apiClient.get).mockReset();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it('maps the detail snake_case payload to camelCase', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: {
        id: 42,
        search_id: 7,
        inquiry_number: 'INQ-2026-001',
        search_terms: ['12345678901', 'alice@example.com'],
        status: 'completed',
        classification: 'RESTRICTED',
        sha256: 'b'.repeat(64),
        size_bytes: 256,
        created_at: '2026-04-01T12:00:00Z',
        created_by_agent_name: 'Alice Investigator',
        evidence_items: [{ id: 100, title: 'DODF', sha256: 'e'.repeat(64) }],
        sources: [
          { id: 1, name: 'Receita Federal', status: 'consolidated' },
          { id: 2, name: 'DODF', status: 'failed' },
        ],
      },
    });

    const detail = await getDossierById('42');

    expect(detail).not.toBeNull();
    expect(detail?.id).toBe('42');
    expect(detail?.searchId).toBe(7);
    expect(detail?.inquiryNumber).toBe('INQ-2026-001');
    expect(detail?.createdByAgentName).toBe('Alice Investigator');
    expect(detail?.isLatestVersion).toBe(true);
    expect(detail?.collectionResults).toEqual([]);
    // Issue #232 — mapper defaults ``personIds`` to ``[]`` when the
    // wire payload omits ``person_ids`` (pre-#232 backend builds).
    expect(detail?.evidenceItems).toEqual([
      {
        id: '100',
        title: 'DODF',
        sha256: 'e'.repeat(64),
        sourceUrl: undefined,
        contentType: undefined,
        previewUrl: undefined,
        createdAt: undefined,
        personIds: [],
      },
    ]);
    expect(detail?.sources).toEqual([
      {
        id: '1',
        name: 'Receita Federal',
        status: 'success',
        detail: undefined,
      },
      { id: '2', name: 'DODF', status: 'failed', detail: undefined },
    ]);
  });

  it('maps evidence person_ids to camelCase personIds (#232)', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: {
        id: 99,
        search_id: 4271,
        inquiry_number: 'INQ-2026-002',
        search_terms: ['12345678901'],
        status: 'completed',
        classification: 'RESTRICTED',
        sha256: 'a'.repeat(64),
        size_bytes: 1024,
        created_at: '2026-04-01T12:00:00Z',
        created_by_agent_name: 'Alice',
        evidence_items: [
          {
            id: 200,
            title: 'DODF',
            sha256: 'b'.repeat(64),
            person_ids: [7001, 7002],
          },
        ],
        sources: [],
      },
    });

    const detail = await getDossierById('99');
    expect(detail?.evidenceItems[0]).toEqual({
      id: '200',
      title: 'DODF',
      sha256: 'b'.repeat(64),
      sourceUrl: undefined,
      contentType: undefined,
      previewUrl: undefined,
      createdAt: undefined,
      personIds: ['7001', '7002'],
    });
  });

  it('returns null on 404', async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(
      new ApiError({
        message: 'not found',
        status: 404,
        code: 'HTTP_404',
        endpoint: '/dossiers/missing',
        method: 'GET',
        retryable: false,
        details: null,
      }),
    );

    const result = await getDossierById('missing');
    expect(result).toBeNull();
  });

  it('throws DossierForbiddenError on 403', async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(
      new ApiError({
        message: 'denied',
        status: 403,
        code: 'HTTP_403',
        endpoint: '/dossiers/42',
        method: 'GET',
        retryable: false,
        details: null,
      }),
    );

    await expect(getDossierById('42')).rejects.toBeInstanceOf(
      DossierForbiddenError,
    );
  });

  it('re-throws non-403/404 ApiError to the caller', async () => {
    const fivexx = new ApiError({
      message: 'boom',
      status: 500,
      code: 'HTTP_500',
      endpoint: '/dossiers/42',
      method: 'GET',
      retryable: true,
      details: null,
    });
    vi.mocked(apiClient.get).mockRejectedValueOnce(fivexx);

    await expect(getDossierById('42')).rejects.toBe(fivexx);
  });
});

describe('dossier revision API contract (#245)', () => {
  beforeEach(() => {
    vi.mocked(apiClient.get).mockReset();
    vi.mocked(apiClient.post).mockReset();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it('posts revision requests using the backend snake_case payload', async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({
      data: {
        search_id: 7,
        dossier_id: 43,
        revised_from_dossier_id: 42,
        status_url: '/api/dossiers/7/status',
        stream_url: '/api/events/stream?search_id=7',
      },
    });

    const response = await reviseDossier({
      searchId: 7,
      dossierId: '42',
      justification: 'Remocao de falso positivo',
      excludedEvidenceIds: ['100'],
      excludedResultIds: ['200'],
    });

    expect(apiClient.post).toHaveBeenCalledWith(
      '/searches/7/dossiers/42/revise',
      {
        justification: 'Remocao de falso positivo',
        excluded_evidence_ids: [100],
        excluded_result_ids: [200],
      },
    );
    expect(response).toEqual({
      searchId: 7,
      dossierId: '43',
      revisedFromDossierId: '42',
      statusUrl: '/api/dossiers/7/status',
      streamUrl: '/api/events/stream?search_id=7',
    });
  });

  it('maps version history and superseded metadata', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: {
        items: [
          {
            id: 43,
            search_id: 7,
            version_number: 2,
            status: 'FINAL',
            is_latest_version: true,
            created_at: '2026-04-02T12:00:00Z',
            created_by_agent_name: 'Alice',
            sha256: 'a'.repeat(64),
            size_bytes: 12,
            parent_dossier_id: 42,
            revision_metadata: {
              justification: 'Remocao de falso positivo',
              excluded_evidence_ids: [100],
              excluded_result_ids: [200, 201],
            },
          },
        ],
      },
    });

    const history = await getDossierVersionHistory(7);

    expect(apiClient.get).toHaveBeenCalledWith('/searches/7/dossiers');
    expect(history).toEqual([
      {
        id: '43',
        searchId: 7,
        versionNumber: 2,
        status: 'completed',
        isLatestVersion: true,
        createdAt: '2026-04-02T12:00:00Z',
        createdByAgentName: 'Alice',
        sha256: 'a'.repeat(64),
        sizeBytes: 12,
        parentDossierId: '42',
        revisionJustification: 'Remocao de falso positivo',
        omittedEvidenceCount: 1,
        omittedResultCount: 2,
      },
    ]);
  });
});
