import { apiClient } from './client';
import {
  ApiError,
  DossierDownloadGoneError,
  DossierForbiddenError,
} from './errors';
import { getCurrentMockUser } from './mock-data';
import type { MockDossierRecord } from './mock-dossiers-data';
import {
  apiRuntime,
  readMockDownloadErrorFlag,
  readMockEmptyDossiersFlag,
} from './runtime';
import type {
  CreateDossierRequest,
  DossierAcceptedResponse,
  DossierClassification,
  DossierDetail,
  DossierLifecycleState,
  DossierLifecycleStatusResponse,
  DossierListItem,
  DossierListQuery,
  DossierListResponse,
  DossierStatus,
  PersonResult,
  ReviseDossierRequest,
} from './types';

/**
 * Lazy-load the dossier mock catalog only when the mock API path actually
 * needs it. This keeps the fixture out of the normal code path and preserves
 * the RBAC scope helper in the same branch as the consumer.
 */
export async function loadMockCatalog(): Promise<MockDossierRecord[]> {
  if (readMockEmptyDossiersFlag()) {
    return [];
  }

  const mod = await import('./mock-dossiers-data');
  return mod.MOCK_DOSSIER_DETAILS;
}

/**
 * RBAC filter mirroring ``backend/src/dossier/service.list_dossiers``:
 *
 * - INVESTIGATOR sees only dossiers they generated (``generatedById === id``).
 * - SUPERVISOR sees all dossiers (the team-scope variant from #163 is not
 *   yet implemented end-to-end; mock follows the simpler shipped rule).
 * - ADMINISTRATOR sees all dossiers.
 *
 * The filter runs **before** ``applyDossierListQuery`` so the user-facing
 * filters (status, dates, etc.) operate on the role-scoped subset, matching
 * the real backend's evaluation order.
 */
function applyMockRoleScope(catalog: MockDossierRecord[]): MockDossierRecord[] {
  const user = getCurrentMockUser();
  if (user.role === 'INVESTIGATOR') {
    return catalog.filter((record) => record.generatedById === user.id);
  }
  return catalog;
}

function stripMockOnlyFields(record: MockDossierRecord): DossierDetail {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const { generatedById, ...detail } = record;
  return detail;
}

function mockDelay(): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, apiRuntime.mockDelayMs);
  });
}

function detailToListItem(d: DossierDetail): DossierListItem {
  return {
    id: d.id,
    versionNumber: d.versionNumber,
    isLatestVersion: d.isLatestVersion,
    createdAt: d.createdAt,
    inquiryNumber: d.inquiryNumber,
    searchTerms: d.searchTerms,
    status: d.status,
    createdByAgentName: d.createdByAgentName,
  };
}

function normalize(s: string): string {
  return s.trim().toLowerCase();
}

/**
 * Parse a ``YYYY-MM-DD`` value (from ``<input type="date">``) as the start of
 * that day **in the user's local timezone**. UTC parsing was wrong here:
 * Brazilian users in UTC-3 picking ``2026-05-04`` would otherwise miss any
 * dossier created between local 21:00 and 23:59 of that day.
 */
function parseDayStart(isoDate: string): number {
  const [year, month, day] = isoDate.split('-').map(Number);
  return new Date(year, month - 1, day, 0, 0, 0, 0).getTime();
}

function parseDayEnd(isoDate: string): number {
  const [year, month, day] = isoDate.split('-').map(Number);
  return new Date(year, month - 1, day, 23, 59, 59, 999).getTime();
}

/** Exposto para testes — aplica filtros, ordenacao e paginacao sobre o catalogo completo. */
export function applyDossierListQuery(
  details: DossierDetail[],
  query: DossierListQuery,
): DossierListResponse {
  const {
    page,
    pageSize,
    sortDirection,
    dateFrom,
    dateTo,
    inquiryNumber,
    searchTerms,
    textSearch,
    status,
  } = query;

  let rows = [...details];

  if (status) {
    rows = rows.filter((d) => d.status === status);
  }

  if (dateFrom) {
    const from = parseDayStart(dateFrom);
    rows = rows.filter((d) => new Date(d.createdAt).getTime() >= from);
  }

  if (dateTo) {
    const to = parseDayEnd(dateTo);
    rows = rows.filter((d) => new Date(d.createdAt).getTime() <= to);
  }

  const inqFilter = inquiryNumber?.trim();
  if (inqFilter) {
    const n = normalize(inqFilter);
    rows = rows.filter((d) => normalize(d.inquiryNumber).includes(n));
  }

  const termsFilter = searchTerms?.trim();
  if (termsFilter) {
    const n = normalize(termsFilter);
    rows = rows.filter((d) =>
      d.searchTerms.some((t) => normalize(t).includes(n)),
    );
  }

  const text = textSearch?.trim();
  if (text) {
    const n = normalize(text);
    rows = rows.filter(
      (d) =>
        normalize(d.inquiryNumber).includes(n) ||
        d.searchTerms.some((t) => normalize(t).includes(n)),
    );
  }

  rows.sort((a, b) => {
    const ta = new Date(a.createdAt).getTime();
    const tb = new Date(b.createdAt).getTime();
    return sortDirection === 'desc' ? tb - ta : ta - tb;
  });

  const total = rows.length;
  const start = (page - 1) * pageSize;
  const slice = rows.slice(start, start + pageSize).map(detailToListItem);

  return {
    items: slice,
    total,
    page,
    pageSize,
  };
}

// Backend snake_case shape — what FastAPI's ``DossierListItemResponse``
// returns at ``GET /api/dossiers``. The frontend uses camelCase
// throughout so we map field-by-field rather than passing the response
// through unchanged.
interface BackendDossierListItem {
  id: number;
  search_id: number;
  version_number?: number;
  is_latest_version?: boolean;
  inquiry_number: string;
  search_terms: string[];
  status: DossierStatus;
  classification: string;
  sha256: string;
  size_bytes: number;
  created_at: string;
  created_by_agent_name: string;
}

interface DossiersApiListEnvelope {
  items: BackendDossierListItem[];
  total: number;
  page: number;
  page_size: number;
}

function mapRealListItem(item: BackendDossierListItem): DossierListItem {
  return {
    id: String(item.id),
    versionNumber: item.version_number ?? 1,
    isLatestVersion: item.is_latest_version ?? true,
    createdAt: item.created_at,
    inquiryNumber: item.inquiry_number,
    searchTerms: item.search_terms,
    status: item.status,
    createdByAgentName: item.created_by_agent_name,
  };
}

function mapRealListEnvelope(
  data: DossiersApiListEnvelope,
): DossierListResponse {
  return {
    items: data.items.map(mapRealListItem),
    total: data.total,
    page: data.page,
    pageSize: data.page_size,
  };
}

// Backend ``DossierDetailResponse`` shape — see
// ``backend/src/dossier/schemas.py``. ``evidence_items`` and ``sources``
// nest snake_case fields that map to camelCase on the frontend; the
// detail mapper recurses through them.
interface BackendDossierEvidenceItem {
  id: number;
  title: string;
  sha256: string;
  // Issue #232 — every Person id linked to this Evidence via the
  // ``evidence_persons`` join table. Optional on the wire because
  // pre-#232 backends don't surface it; the mapper defaults to ``[]``.
  person_ids?: number[];
}

interface BackendDossierSourceItem {
  id: number;
  name: string;
  status: string;
}

interface BackendDossierPerson {
  id: number;
  full_name_normalized: string;
  first_name: string | null;
  surname: string | null;
  names_aliases: string[];
  phones: string[];
  emails: string[];
  addresses: string[];
  confidence_score: number;
  sources: string[];
  created_at: string;
}

interface BackendDossierDetail {
  id: number;
  search_id: number;
  version_number?: number;
  is_latest_version?: boolean;
  supersedes_dossier_id?: number | null;
  revision_metadata?: {
    justification?: string | null;
    omitted_evidence_ids?: number[];
    omitted_collection_result_ids?: number[];
  };
  inquiry_number: string;
  search_terms: string[];
  status: DossierStatus;
  classification: string;
  sha256: string;
  size_bytes: number;
  created_at: string;
  created_by_agent_name: string;
  evidence_items: BackendDossierEvidenceItem[];
  sources: BackendDossierSourceItem[];
  persons?: BackendDossierPerson[];
  versions?: BackendDossierVersionItem[];
}

interface BackendDossierVersionItem {
  id: number;
  version_number: number;
  status: DossierStatus;
  backend_status: string;
  is_latest_version: boolean;
  created_at: string;
  sha256: string;
}

function mapBackendPerson(item: BackendDossierPerson): PersonResult {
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

function mapRealDetail(data: BackendDossierDetail): DossierDetail {
  return {
    id: String(data.id),
    searchId: data.search_id,
    versionNumber: data.version_number ?? 1,
    isLatestVersion: data.is_latest_version ?? true,
    supersedesDossierId: data.supersedes_dossier_id ?? null,
    revisionMetadata: {
      justification: data.revision_metadata?.justification ?? null,
      omittedEvidenceIds: data.revision_metadata?.omitted_evidence_ids ?? [],
      omittedCollectionResultIds:
        data.revision_metadata?.omitted_collection_result_ids ?? [],
    },
    createdAt: data.created_at,
    inquiryNumber: data.inquiry_number,
    searchTerms: data.search_terms,
    status: data.status,
    createdByAgentName: data.created_by_agent_name,
    evidenceItems: data.evidence_items.map((e) => ({
      id: String(e.id),
      title: e.title,
      sha256: e.sha256,
      personIds: (e.person_ids ?? []).map(String),
    })),
    sources: data.sources.map((s) => ({
      id: String(s.id),
      name: s.name,
      // Backend ``CollectionResult.status`` (e.g. ``consolidated`` |
      // ``pending`` | ``failed``) is mapped to the frontend's narrower
      // ``SourceConsultStatus`` enum at the boundary so the UI badge
      // logic doesn't have to know about backend lifecycle codes.
      status: mapBackendSourceStatus(s.status),
      detail: undefined,
    })),
    persons: (data.persons ?? []).map(mapBackendPerson),
    versions: (data.versions ?? []).map((v) => ({
      id: String(v.id),
      versionNumber: v.version_number,
      status: v.status,
      backendStatus: v.backend_status,
      isLatestVersion: v.is_latest_version,
      createdAt: v.created_at,
      sha256: v.sha256,
    })),
  };
}

function mapBackendSourceStatus(
  backend: string,
): import('./types').SourceConsultStatus {
  switch (backend) {
    case 'consolidated':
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

export async function listDossiers(
  query: DossierListQuery,
): Promise<DossierListResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const catalog = await loadMockCatalog();
    const scoped = applyMockRoleScope(catalog);
    return applyDossierListQuery(scoped, query);
  }

  const response = await apiClient.get<DossiersApiListEnvelope>('/dossiers', {
    params: {
      page: query.page,
      page_size: query.pageSize,
      sort_direction: query.sortDirection,
      date_from: query.dateFrom || undefined,
      date_to: query.dateTo || undefined,
      inquiry_number: query.inquiryNumber || undefined,
      search_terms: query.searchTerms || undefined,
      text_search: query.textSearch || undefined,
      status: (query.status || undefined) as DossierStatus | undefined,
    },
  });

  return mapRealListEnvelope(response.data);
}

export async function getDossierById(
  id: string,
): Promise<DossierDetail | null> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const catalog = await loadMockCatalog();
    const record = catalog.find((d) => d.id === id);
    if (!record) {
      return null;
    }
    // Mirror real backend RBAC: INVESTIGATOR who is not the owner gets a
    // 403 (DossierForbiddenError) — distinct from a 404 / null response so
    // the detail page renders the dedicated "Acesso negado" branch (#155).
    const user = getCurrentMockUser();
    if (user.role === 'INVESTIGATOR' && record.generatedById !== user.id) {
      throw new DossierForbiddenError({
        endpoint: `/dossiers/${id}`,
        method: 'GET',
        details: { detail: 'mock_role_scope' },
      });
    }
    return stripMockOnlyFields(record);
  }

  try {
    const response = await apiClient.get<BackendDossierDetail>(
      `/dossiers/${id}`,
    );
    return mapRealDetail(response.data);
  } catch (error) {
    if (error instanceof ApiError) {
      // 404 — no such dossier. Caller renders the "não encontrado" empty
      // state; null is the sentinel.
      if (error.status === 404) {
        return null;
      }
      // 403 — RBAC denial (issue #155). Distinct from 404 so the UI can
      // show "você não tem permissão" instead of the generic empty state.
      if (error.status === 403) {
        throw new DossierForbiddenError({
          endpoint: error.endpoint,
          method: error.method,
          details: error.details,
        });
      }
    }
    // Network / 5xx / 401 — surface to the caller's error alert path.
    throw error;
  }
}

/**
 * Issue #154 — fetch a presigned MinIO download URL for the dossier PDF.
 *
 * Returns ``{downloadUrl, expiresAt}`` (camelCase) mapped from the
 * backend's snake_case envelope. The caller is expected to redirect
 * the browser to ``downloadUrl`` (e.g. ``window.location.assign``) so
 * the bytes flow MinIO → browser without crossing the FastAPI process.
 *
 * Throws ``DossierDownloadGoneError`` for 410 (object missing in
 * MinIO), ``DossierForbiddenError`` for 403 (RBAC), and re-throws other
 * ApiErrors for the caller's generic error path.
 */
export interface DossierDownloadUrl {
  downloadUrl: string;
  expiresAt: string;
}

interface BackendDossierDownloadResponse {
  download_url: string;
  expires_at: string;
}

export async function getDossierDownloadUrl(
  id: string,
): Promise<DossierDownloadUrl> {
  if (apiRuntime.useMockApi) {
    // Mock branch: keep the existing in-browser blob behaviour by
    // returning a sentinel URL the page recognizes. The detail page
    // checks ``apiRuntime.useMockApi`` itself and falls back to
    // ``triggerMockPdfDownload`` so this function only runs against
    // the real backend in practice — *unless* the test forces a
    // download error via the ``?downloadError=forbidden|gone`` URL flag
    // (issue #15 visual regression for the 403 / 410 alert states).
    await new Promise((resolve) =>
      window.setTimeout(resolve, apiRuntime.mockDelayMs),
    );
    const forced = readMockDownloadErrorFlag();
    if (forced === 'forbidden') {
      throw new DossierForbiddenError({
        endpoint: `/dossiers/${id}/pdf`,
        method: 'GET',
        details: { detail: 'mock_forced_forbidden' },
      });
    }
    if (forced === 'gone') {
      throw new DossierDownloadGoneError({
        endpoint: `/dossiers/${id}/pdf`,
        method: 'GET',
        details: { detail: 'mock_forced_gone' },
      });
    }
    return {
      downloadUrl: `mock://dossier/${id}.pdf`,
      expiresAt: new Date(Date.now() + 5 * 60 * 1000).toISOString(),
    };
  }

  try {
    const response = await apiClient.get<BackendDossierDownloadResponse>(
      `/dossiers/${id}/pdf`,
    );
    return {
      downloadUrl: response.data.download_url,
      expiresAt: response.data.expires_at,
    };
  } catch (error) {
    if (error instanceof ApiError) {
      if (error.status === 410) {
        throw new DossierDownloadGoneError({
          endpoint: error.endpoint,
          method: error.method,
          details: error.details,
        });
      }
      if (error.status === 403) {
        throw new DossierForbiddenError({
          endpoint: error.endpoint,
          method: error.method,
          details: error.details,
        });
      }
    }
    throw error;
  }
}

/* -------------------------------------------------------------------------
 * Issues #14 / #63 / #64 — investigator workflow
 * -----------------------------------------------------------------------*/

interface BackendCreateDossierRequest {
  search_id: number;
  classification: DossierClassification;
}

interface BackendDossierAcceptedResponse {
  search_id: number;
  status_url: string;
  stream_url: string;
}

interface BackendDossierLifecycleStatusResponse {
  search_id: number;
  state: DossierLifecycleState;
  dossier_id: number | null;
  classification: DossierClassification | null;
  sha256: string | null;
  created_at: string | null;
}

/**
 * ``POST /api/dossiers`` — dispatch dossier generation for a completed
 * search. Returns 202 + the URLs the page subscribes to. The caller
 * polls :func:`getDossierStatusBySearchId` (or listens for the
 * ``DOSSIER_GENERATION_COMPLETED`` SSE event) to detect readiness.
 *
 * Mock branch synthesises a search-id-keyed lifecycle entry that the
 * mock status reader transitions to ``final`` after two ticks so the
 * page can demo the full happy path under ``VITE_USE_MOCK_API=true``.
 */
export async function createDossier(
  payload: CreateDossierRequest,
): Promise<DossierAcceptedResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const { startMockDossierGeneration } = await import('./mock-search-events');
    startMockDossierGeneration(payload.searchId, payload.classification);
    return {
      searchId: payload.searchId,
      statusUrl: `/api/dossiers/${payload.searchId}/status`,
      streamUrl: `/api/events/stream?search_id=${payload.searchId}`,
    };
  }

  const body: BackendCreateDossierRequest = {
    search_id: payload.searchId,
    classification: payload.classification,
  };
  const response = await apiClient.post<BackendDossierAcceptedResponse>(
    '/dossiers',
    body,
  );
  return {
    searchId: response.data.search_id,
    statusUrl: response.data.status_url,
    streamUrl: response.data.stream_url,
  };
}

interface BackendReviseDossierRequest {
  justification: string;
  omitted_evidence_ids: number[];
  omitted_collection_result_ids: number[];
}

export async function reviseDossier(
  payload: ReviseDossierRequest,
): Promise<DossierAcceptedResponse> {
  const body: BackendReviseDossierRequest = {
    justification: payload.justification,
    omitted_evidence_ids: payload.omittedEvidenceIds,
    omitted_collection_result_ids: payload.omittedCollectionResultIds,
  };

  if (apiRuntime.useMockApi) {
    await mockDelay();
    const catalog = await loadMockCatalog();
    const record = catalog.find((d) => d.id === payload.dossierId);
    const searchId = record?.searchId ?? 0;
    if (searchId > 0) {
      const { startMockDossierGeneration } =
        await import('./mock-search-events');
      startMockDossierGeneration(searchId, 'RESTRICTED', Number(record?.id));
    }
    return {
      searchId,
      statusUrl: `/api/dossiers/${searchId}/status`,
      streamUrl: `/api/events/stream?search_id=${searchId}`,
    };
  }

  const response = await apiClient.post<BackendDossierAcceptedResponse>(
    `/dossiers/${payload.dossierId}/revisions`,
    body,
  );
  return {
    searchId: response.data.search_id,
    statusUrl: response.data.status_url,
    streamUrl: response.data.stream_url,
  };
}

/**
 * ``GET /api/dossiers/{search_id}/status`` — keyed on **search_id** (not
 * dossier_id) so the page can poll before the dossier row exists. Always
 * returns 200 with a state field; the page advances the UI when state
 * flips to ``final`` and ``dossier_id`` is populated.
 */
export async function getDossierStatusBySearchId(
  searchId: number,
): Promise<DossierLifecycleStatusResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const { getMockDossierLifecycleStatus } =
      await import('./mock-search-events');
    return getMockDossierLifecycleStatus(searchId);
  }

  const response = await apiClient.get<BackendDossierLifecycleStatusResponse>(
    `/dossiers/${searchId}/status`,
  );
  return {
    searchId: response.data.search_id,
    state: response.data.state,
    dossierId: response.data.dossier_id,
    classification: response.data.classification,
    sha256: response.data.sha256,
    createdAt: response.data.created_at,
  };
}
