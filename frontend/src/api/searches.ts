import { apiClient } from './client';
import { getCurrentMockUser } from './mock-data';
import {
  MOCK_SEARCH_RECORDS,
  type MockSearchRecord,
} from './mock-searches-data';
import { apiRuntime } from './runtime';
import type {
  CreateSearchRequest,
  PersonResult,
  ScraperRunStatus,
  SearchAcceptedResponse,
  SearchAuditTrailItem,
  SearchListItem,
  SearchListQuery,
  SearchListResponse,
  SearchResultsResponse,
  SearchResultsSourceSummary,
  SearchStatus,
  SearchStatusResponse,
  SearchWorkerStatus,
  SourceConsultStatus,
} from './types';

function mockDelay(): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, apiRuntime.mockDelayMs);
  });
}

/**
 * Mock RBAC mirroring ``backend.src.orchestration.service.list_searches``:
 *
 * - INVESTIGATOR sees only ``createdById === user.id``.
 * - SUPERVISOR / ADMINISTRATOR see everything (the team-scope variant
 *   the real backend ships isn't reproduced in mock — same simplification
 *   the dossier mock takes).
 */
function applyMockRoleScope(catalog: MockSearchRecord[]): MockSearchRecord[] {
  const user = getCurrentMockUser();
  if (user.role === 'INVESTIGATOR') {
    return catalog.filter((row) => row.createdById === user.id);
  }
  return catalog;
}

function parseDayStart(isoDate: string): number {
  const [year, month, day] = isoDate.split('-').map(Number);
  return new Date(year, month - 1, day, 0, 0, 0, 0).getTime();
}

function parseDayEnd(isoDate: string): number {
  const [year, month, day] = isoDate.split('-').map(Number);
  return new Date(year, month - 1, day, 23, 59, 59, 999).getTime();
}

export function applySearchListQuery(
  rows: MockSearchRecord[],
  query: SearchListQuery,
): SearchListResponse {
  const {
    page,
    pageSize,
    sortDirection,
    dateFrom,
    dateTo,
    inquiryNumber,
    status,
  } = query;

  let filtered = [...rows];

  if (dateFrom) {
    const start = parseDayStart(dateFrom);
    filtered = filtered.filter(
      (row) => new Date(row.createdAt).getTime() >= start,
    );
  }
  if (dateTo) {
    const end = parseDayEnd(dateTo);
    filtered = filtered.filter(
      (row) => new Date(row.createdAt).getTime() <= end,
    );
  }
  if (inquiryNumber && inquiryNumber.trim()) {
    const needle = inquiryNumber.trim().toLowerCase();
    filtered = filtered.filter((row) =>
      row.inquiryNumber.toLowerCase().includes(needle),
    );
  }
  if (status) {
    filtered = filtered.filter((row) => row.status === status);
  }

  filtered.sort((a, b) => {
    const ta = new Date(a.createdAt).getTime();
    const tb = new Date(b.createdAt).getTime();
    return sortDirection === 'asc' ? ta - tb : tb - ta;
  });

  const total = filtered.length;
  const start = (page - 1) * pageSize;
  const slice = filtered.slice(start, start + pageSize).map(stripMockOnly);

  return { items: slice, total, page, pageSize };
}

function stripMockOnly(record: MockSearchRecord): SearchListItem {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const { createdById, ...rest } = record;
  return rest;
}

interface BackendSearchListItem {
  id: number;
  inquiry_number: string;
  search_terms: string[];
  status: SearchStatus;
  created_at: string;
  created_by_agent_name: string;
  dossier_id: number | null;
}

interface BackendListEnvelope {
  items: BackendSearchListItem[];
  total: number;
  page: number;
  page_size: number;
}

function mapItem(item: BackendSearchListItem): SearchListItem {
  return {
    id: item.id,
    inquiryNumber: item.inquiry_number,
    searchTerms: item.search_terms,
    status: item.status,
    createdAt: item.created_at,
    createdByAgentName: item.created_by_agent_name,
    dossierId: item.dossier_id,
  };
}

export async function listSearches(
  query: SearchListQuery,
): Promise<SearchListResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const scoped = applyMockRoleScope(MOCK_SEARCH_RECORDS);
    return applySearchListQuery(scoped, query);
  }

  const response = await apiClient.get<BackendListEnvelope>('/searches', {
    params: {
      page: query.page,
      page_size: query.pageSize,
      sort_direction: query.sortDirection,
      date_from: query.dateFrom || undefined,
      date_to: query.dateTo || undefined,
      inquiry_number: query.inquiryNumber || undefined,
      status: (query.status || undefined) as SearchStatus | undefined,
    },
  });

  return {
    items: response.data.items.map(mapItem),
    total: response.data.total,
    page: response.data.page,
    pageSize: response.data.page_size,
  };
}

/* -------------------------------------------------------------------------
 * Issues #14 / #63 / #64 — investigator workflow
 * -----------------------------------------------------------------------*/

interface BackendCriterionInput {
  criterion_type: string;
  criterion_value: string;
}

interface BackendCreateSearchRequest {
  inquiry_number: string;
  cpf?: string | null;
  criterios: BackendCriterionInput[];
}

interface BackendSearchAcceptedResponse {
  search_id: number;
  status_url: string;
  stream_url: string;
  in_flight: number | null;
  details?: Record<string, unknown>;
}

interface BackendSearchWorkerStatus {
  status: ScraperRunStatus;
  result_count?: number;
  error?: string;
  [key: string]: unknown;
}

interface BackendSearchAuditTrailItem {
  action: string;
  actor: string;
  created_at: string;
  payload: Record<string, unknown>;
}

interface BackendSearchStatusResponse {
  search_id: number;
  status: SearchStatus;
  fetched_at: string;
  workers: Record<string, BackendSearchWorkerStatus>;
  audit_trail: BackendSearchAuditTrailItem[];
}

function mapWorker(raw: BackendSearchWorkerStatus): SearchWorkerStatus {
  // Pass-through unknown keys so future Redis-driven fields surface in
  // the UI without a frontend type change. ``result_count`` is the one
  // we standardise to camelCase up-front because the cards render it.
  const { result_count, ...rest } = raw;
  return {
    ...rest,
    status: raw.status,
    resultCount: typeof result_count === 'number' ? result_count : undefined,
  };
}

function mapAuditTrailItem(
  raw: BackendSearchAuditTrailItem,
): SearchAuditTrailItem {
  return {
    action: raw.action,
    actor: raw.actor,
    createdAt: raw.created_at,
    payload: raw.payload,
  };
}

function buildBackendCreateBody(
  payload: CreateSearchRequest,
): BackendCreateSearchRequest {
  const body: BackendCreateSearchRequest = {
    inquiry_number: payload.inquiryNumber.trim(),
    criterios: payload.criterios.map((c) => ({
      criterion_type: c.criterionType,
      criterion_value: c.criterionValue.trim(),
    })),
  };
  const cpfTrimmed = payload.cpf?.trim();
  if (cpfTrimmed) {
    body.cpf = cpfTrimmed;
  }
  return body;
}

/**
 * ``POST /api/searches`` — start a new search and receive ``search_id``.
 *
 * Mock branch returns a pseudo-random id so the page can navigate to the
 * progress route under ``VITE_USE_MOCK_API=true`` without a backend.
 * Real branch sends the body the orchestrator's ``CreateSearchRequest``
 * expects (see ``backend/src/orchestration/schemas.py``).
 */
export async function createSearch(
  payload: CreateSearchRequest,
): Promise<SearchAcceptedResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const searchId = Math.floor(Date.now() % 1_000_000) + 9000;
    return {
      searchId,
      statusUrl: `/api/searches/${searchId}/status`,
      streamUrl: `/api/events/stream?search_id=${searchId}`,
      inFlight: null,
    };
  }

  const response = await apiClient.post<BackendSearchAcceptedResponse>(
    '/searches',
    buildBackendCreateBody(payload),
  );
  return {
    searchId: response.data.search_id,
    statusUrl: response.data.status_url,
    streamUrl: response.data.stream_url,
    inFlight: response.data.in_flight,
  };
}

/**
 * ``GET /api/searches/{search_id}/status`` — orchestrator's view used as
 * the polling fallback when SSE is unavailable. The ``workers`` dict is
 * usually empty until the worker tier (#21) wires the Redis status keys;
 * the progress page hydrates scraper cards from SSE events instead.
 *
 * TODO(issue-#210): hydrate scraper cards from this response when the
 * worker tier (#21) populates ``task:{search_id}:status:{name}`` keys.
 */
export async function getSearchStatus(
  searchId: number,
): Promise<SearchStatusResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const { getMockSearchStatus } = await import('./mock-search-events');
    return getMockSearchStatus(searchId);
  }

  const response = await apiClient.get<BackendSearchStatusResponse>(
    `/searches/${searchId}/status`,
  );
  const workers: Record<string, SearchWorkerStatus> = {};
  for (const [name, raw] of Object.entries(response.data.workers || {})) {
    workers[name] = mapWorker(raw);
  }
  return {
    searchId: response.data.search_id,
    status: response.data.status,
    fetchedAt: response.data.fetched_at,
    workers,
    auditTrail: (response.data.audit_trail || []).map(mapAuditTrailItem),
  };
}

interface BackendSourceSummary {
  nome?: string;
  name?: string;
  status?: string;
  total?: number;
  result_count?: number;
  resultCount?: number;
  resultados?: unknown[];
}

interface BackendSearchResultsEnvelope {
  search_id?: number;
  status?: SearchStatus;
  // Backend ``preparar_dados_para_relatorio`` returns a complex shape;
  // we only commit to the one field the summary panel reads. Everything
  // else flows through ``raw`` for consumers that want it.
  fontes?: BackendSourceSummary[];
  sources?: BackendSourceSummary[];
  // Issue #56 — entities-extracted array surfaced by the orchestration
  // wrapper (not by ``preparar_dados_para_relatorio``). Always present.
  persons?: BackendPersonResult[];
  [key: string]: unknown;
}

interface BackendPersonResult {
  id: number;
  full_name_normalized: string;
  first_name: string | null;
  surname: string | null;
  names_aliases: string[];
  phones: string[];
  emails: string[];
  addresses: string[];
  confidence_score: number;
  sources?: string[];
  created_at: string;
}

function mapBackendPersonResult(item: BackendPersonResult): PersonResult {
  return {
    id: item.id,
    fullName: item.full_name_normalized,
    firstName: item.first_name,
    surname: item.surname,
    aliases: item.names_aliases ?? [],
    phones: item.phones ?? [],
    emails: item.emails ?? [],
    addresses: item.addresses ?? [],
    confidenceScore: item.confidence_score,
    sources: item.sources ?? [],
    createdAt: item.created_at,
  };
}

function mapBackendSourceStatusToConsultStatus(
  status: string | undefined,
): SourceConsultStatus {
  switch (status) {
    case 'consolidated':
    case 'success':
      return 'success';
    case 'failed':
      return 'failed';
    case 'pending':
      return 'pending';
    case 'skipped':
      return 'skipped';
    default:
      return 'pending';
  }
}

/**
 * ``GET /api/searches/{search_id}/results`` — aggregated results for the
 * Resultados Summary panel. Returns 409 while the search is still
 * running; the caller is expected to retry once the lifecycle event
 * (or polling status) flips to ``completed | partial | failed``.
 */
export async function getSearchResults(
  searchId: number,
): Promise<SearchResultsResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const { getMockSearchResults } = await import('./mock-search-events');
    return getMockSearchResults(searchId);
  }

  const response = await apiClient.get<BackendSearchResultsEnvelope>(
    `/searches/${searchId}/results`,
  );
  const fontes = response.data.fontes || response.data.sources || [];
  const sources: SearchResultsSourceSummary[] = fontes.map((f) => {
    const resultsCount =
      typeof f.total === 'number'
        ? f.total
        : typeof f.result_count === 'number'
          ? f.result_count
          : typeof f.resultCount === 'number'
            ? f.resultCount
            : Array.isArray(f.resultados)
              ? f.resultados.length
              : 0;
    return {
      name: (f.nome || f.name || 'fonte') as string,
      resultCount: resultsCount,
      status: mapBackendSourceStatusToConsultStatus(f.status),
    };
  });
  const totalResults = sources.reduce((sum, s) => sum + s.resultCount, 0);
  const persons = (response.data.persons ?? []).map(mapBackendPersonResult);
  return {
    searchId,
    status: (response.data.status || 'completed') as SearchStatus,
    sources,
    totalResults,
    persons,
    raw: response.data as Record<string, unknown>,
  };
}
