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
  DossierCollectionResultItem,
  DossierDetail,
  DossierEntityField,
  DossierLifecycleState,
  DossierLifecycleStatusResponse,
  DossierListItem,
  DossierListQuery,
  DossierListResponse,
  DossierRevisionAcceptedResponse,
  DossierStatus,
  DossierVersionHistoryItem,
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

  let rows = details.filter((d) => d.isLatestVersion);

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
  version_number?: number | null;
  is_latest_version?: boolean | null;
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
    versionNumber: item.version_number ?? undefined,
    isLatestVersion: item.is_latest_version ?? undefined,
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
  source_url?: string | null;
  content_type?: string | null;
  preview_url?: string | null;
  created_at?: string | null;
  // Issue #232 — every Person id linked to this Evidence via the
  // ``evidence_persons`` join table. Optional on the wire because
  // pre-#232 backends don't surface it; the mapper defaults to ``[]``.
  person_ids?: number[];
}

interface BackendDossierCollectionResultItem {
  id: number;
  source_id?: number | null;
  source_name?: string | null;
  source?: string | null;
  name?: string | null;
  status?: string | null;
  title?: string | null;
  entity_title?: string | null;
  subtitle?: string | null;
  summary_fields?: unknown;
  raw_data?: unknown;
  technical_data?: unknown;
  person_ids?: number[];
  collected_at?: string | null;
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
  inquiry_number: string;
  search_terms: string[];
  status: DossierStatus;
  classification: string;
  sha256: string;
  size_bytes: number;
  created_at: string;
  created_by_agent_name: string;
  is_latest_version?: boolean;
  version_number?: number | null;
  parent_dossier_id?: number | null;
  evidence_items: BackendDossierEvidenceItem[];
  collection_results?: BackendDossierCollectionResultItem[];
  sources: BackendDossierSourceItem[];
  persons?: BackendDossierPerson[];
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

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function stringifyFieldValue(value: unknown): string {
  if (value === null || value === undefined) {
    return '';
  }
  if (
    typeof value === 'string' ||
    typeof value === 'number' ||
    typeof value === 'boolean'
  ) {
    return String(value);
  }
  if (Array.isArray(value)) {
    return value.map(stringifyFieldValue).filter(Boolean).join(', ');
  }
  return JSON.stringify(value);
}

function humanizeFieldLabel(key: string): string {
  return key
    .replace(/[_-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function extractSummaryFields(
  summaryFields: unknown,
  technicalData: Record<string, unknown>,
): DossierEntityField[] {
  if (Array.isArray(summaryFields)) {
    return summaryFields
      .filter(isRecord)
      .map((entry) => {
        const label = stringifyFieldValue(entry.label);
        const value = stringifyFieldValue(entry.value);
        return label && value ? { label, value } : null;
      })
      .filter((entry): entry is DossierEntityField => entry !== null);
  }

  if (isRecord(summaryFields)) {
    return Object.entries(summaryFields)
      .map(([key, value]) => {
        const text = stringifyFieldValue(value);
        return text ? { label: humanizeFieldLabel(key), value: text } : null;
      })
      .filter((entry): entry is DossierEntityField => entry !== null);
  }

  const preferred = ['nome', 'name', 'full_name', 'cpf', 'documento', 'status'];
  const entries = Object.entries(technicalData);
  const picked: DossierEntityField[] = [];
  for (const preferredKey of preferred) {
    const found = entries.find(
      ([key]) => key.toLowerCase() === preferredKey.toLowerCase(),
    );
    if (found) {
      const [key, value] = found;
      const text = stringifyFieldValue(value);
      if (text) {
        picked.push({ label: humanizeFieldLabel(key), value: text });
      }
    }
  }
  return picked;
}

function firstTextValue(
  record: Record<string, unknown>,
  keys: string[],
): string | undefined {
  for (const [key, value] of Object.entries(record)) {
    if (keys.includes(key.toLowerCase())) {
      const text = stringifyFieldValue(value);
      if (text) {
        return text;
      }
    }
  }
  return undefined;
}

function mapBackendCollectionResult(
  item: BackendDossierCollectionResultItem,
): DossierCollectionResultItem {
  const technicalData = isRecord(item.technical_data)
    ? item.technical_data
    : isRecord(item.raw_data)
      ? item.raw_data
      : {};
  const sourceName =
    item.source_name || item.source || item.name || 'Fonte sem nome';
  const titleFromData = firstTextValue(technicalData, [
    'nome',
    'name',
    'full_name',
    'cpf',
    'documento',
    'title',
  ]);

  return {
    id: String(item.id),
    sourceName,
    status: mapBackendSourceStatus(item.status ?? undefined),
    title:
      item.entity_title ||
      item.title ||
      titleFromData ||
      `Resultado ${String(item.id)}`,
    subtitle: item.subtitle ?? undefined,
    summaryFields: extractSummaryFields(item.summary_fields, technicalData),
    technicalData,
    personIds: (item.person_ids ?? []).map(String),
    collectedAt: item.collected_at ?? undefined,
  };
}

function mapRealDetail(data: BackendDossierDetail): DossierDetail {
  return {
    id: String(data.id),
    searchId: data.search_id,
    createdAt: data.created_at,
    inquiryNumber: data.inquiry_number,
    searchTerms: data.search_terms,
    status: data.status,
    sha256: data.sha256 || undefined,
    createdByAgentName: data.created_by_agent_name,
    isLatestVersion: data.is_latest_version ?? true,
    versionNumber: data.version_number ?? undefined,
    parentDossierId:
      data.parent_dossier_id === null || data.parent_dossier_id === undefined
        ? null
        : String(data.parent_dossier_id),
    evidenceItems: data.evidence_items.map((e) => ({
      id: String(e.id),
      title: e.title,
      sha256: e.sha256,
      sourceUrl: e.source_url ?? undefined,
      contentType: e.content_type ?? undefined,
      previewUrl: e.preview_url ?? undefined,
      createdAt: e.created_at ?? undefined,
      personIds: (e.person_ids ?? []).map(String),
    })),
    collectionResults: (data.collection_results ?? []).map(
      mapBackendCollectionResult,
    ),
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
  };
}

function mapBackendSourceStatus(
  backend: string | undefined,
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

/**
 * Stream dossier PDF bytes through the backend API.
 *
 * Avoids exposing a direct S3 pre-signed URL to the browser, which breaks
 * in environments where the S3 public endpoint is not reachable (e.g. behind
 * a university reverse proxy that only exposes the /api/ path).
 */
export async function streamDossierPdf(id: string | number): Promise<Blob> {
  if (apiRuntime.useMockApi) {
    await new Promise((resolve) => window.setTimeout(resolve, apiRuntime.mockDelayMs));
    return new Blob(['%PDF-1.4 mock'], { type: 'application/pdf' });
  }
  try {
    const response = await apiClient.get<Blob>(`/dossiers/${id}/pdf/stream`, {
      responseType: 'blob',
    });
    return response.data;
  } catch (error) {
    if (error instanceof ApiError) {
      if (error.status === 410) throw new DossierDownloadGoneError({ endpoint: error.endpoint, method: error.method, details: error.details });
      if (error.status === 403) throw new DossierForbiddenError({ endpoint: error.endpoint, method: error.method, details: error.details });
    }
    throw error;
  }
}

/* -------------------------------------------------------------------------
 * Issues #14 / #63 / #64 — investigator workflow
 * -----------------------------------------------------------------------*/

/* -------------------------------------------------------------------------
 * Issue #245 - dossier revision UI contract
 * -----------------------------------------------------------------------*/

interface BackendDossierRevisionRequest {
  justification: string;
  excluded_evidence_ids: number[];
  excluded_result_ids: number[];
}

interface BackendDossierRevisionAcceptedResponse {
  search_id: number;
  dossier_id: number;
  revised_from_dossier_id: number;
  status_url: string;
  stream_url: string;
}

interface BackendDossierVersionItem {
  id: number;
  search_id?: number;
  version_number?: number | null;
  status: string;
  is_latest_version?: boolean;
  created_at: string;
  created_by_agent_name?: string | null;
  sha256?: string | null;
  size_bytes?: number | null;
  parent_dossier_id?: number | null;
  revision_metadata?: unknown;
}

type BackendDossierVersionEnvelope =
  | BackendDossierVersionItem[]
  | { items?: BackendDossierVersionItem[] };

function numericIds(ids: string[]): number[] {
  return ids
    .map((id) => Number(id))
    .filter((id) => Number.isInteger(id) && id > 0);
}

function mapBackendDossierStatus(status: string): DossierStatus {
  switch (status) {
    case 'completed':
    case 'FINAL':
    case 'SUPERSEDED':
      return 'completed';
    case 'in_progress':
    case 'DRAFT':
      return 'in_progress';
    case 'failed':
    case 'REVOKED':
      return 'failed';
    default:
      return 'in_progress';
  }
}

function metadataOmittedCount(
  metadata: unknown,
  key: 'excluded_evidence_ids' | 'excluded_result_ids',
): number {
  if (!isRecord(metadata)) {
    return 0;
  }
  const found = Object.entries(metadata).find(([entryKey]) => entryKey === key);
  if (!found || !Array.isArray(found[1])) {
    return 0;
  }
  return found[1].length;
}

function metadataJustification(metadata: unknown): string | undefined {
  if (!isRecord(metadata)) {
    return undefined;
  }
  const found = Object.entries(metadata).find(
    ([entryKey]) => entryKey === 'justification',
  );
  if (!found) {
    return undefined;
  }
  const text = stringifyFieldValue(found[1]);
  return text || undefined;
}

function buildCurrentVersionItem(
  detail: DossierDetail,
): DossierVersionHistoryItem {
  return {
    id: detail.id,
    searchId: detail.searchId,
    versionNumber: detail.versionNumber ?? 1,
    status: detail.status,
    isLatestVersion: detail.isLatestVersion,
    createdAt: detail.createdAt,
    createdByAgentName: detail.createdByAgentName,
    parentDossierId: detail.parentDossierId,
    omittedEvidenceCount: 0,
    omittedResultCount: 0,
  };
}

function mapBackendVersionItem(
  item: BackendDossierVersionItem,
  fallbackSearchId: number,
  index: number,
): DossierVersionHistoryItem {
  return {
    id: String(item.id),
    searchId: item.search_id ?? fallbackSearchId,
    versionNumber: item.version_number ?? index + 1,
    status: mapBackendDossierStatus(item.status),
    isLatestVersion: item.is_latest_version ?? false,
    createdAt: item.created_at,
    createdByAgentName: item.created_by_agent_name ?? '',
    sha256: item.sha256 ?? undefined,
    sizeBytes: item.size_bytes ?? undefined,
    parentDossierId:
      item.parent_dossier_id === null || item.parent_dossier_id === undefined
        ? null
        : String(item.parent_dossier_id),
    revisionJustification: metadataJustification(item.revision_metadata),
    omittedEvidenceCount: metadataOmittedCount(
      item.revision_metadata,
      'excluded_evidence_ids',
    ),
    omittedResultCount: metadataOmittedCount(
      item.revision_metadata,
      'excluded_result_ids',
    ),
  };
}

export async function reviseDossier(
  payload: ReviseDossierRequest,
): Promise<DossierRevisionAcceptedResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const mod = await import('./mock-dossiers-data');
    return mod.createMockDossierRevision(payload);
  }

  const body: BackendDossierRevisionRequest = {
    justification: payload.justification,
    excluded_evidence_ids: numericIds(payload.excludedEvidenceIds),
    excluded_result_ids: numericIds(payload.excludedResultIds),
  };
  const response = await apiClient.post<BackendDossierRevisionAcceptedResponse>(
    `/searches/${payload.searchId}/dossiers/${payload.dossierId}/revise`,
    body,
  );
  return {
    searchId: response.data.search_id,
    dossierId: String(response.data.dossier_id),
    revisedFromDossierId: String(response.data.revised_from_dossier_id),
    statusUrl: response.data.status_url,
    streamUrl: response.data.stream_url,
  };
}

export async function approveDossier(
  searchId: number,
  dossierId: string,
  notes: string,
): Promise<{ searchId: number; dossierId: string; approvedAt: string }> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    return { searchId, dossierId, approvedAt: new Date().toISOString() };
  }
  const response = await apiClient.post<{
    search_id: number;
    dossier_id: number;
    approved_at: string;
  }>(`/searches/${searchId}/dossiers/${dossierId}/approve`, { notes });
  return {
    searchId: response.data.search_id,
    dossierId: String(response.data.dossier_id),
    approvedAt: response.data.approved_at,
  };
}

export async function getDossierVersionHistory(
  searchId: number,
  currentDossier?: DossierDetail,
): Promise<DossierVersionHistoryItem[]> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const mod = await import('./mock-dossiers-data');
    return mod.getMockDossierVersionHistory(searchId, currentDossier);
  }

  try {
    const response = await apiClient.get<BackendDossierVersionEnvelope>(
      `/searches/${searchId}/dossiers`,
    );
    const items = Array.isArray(response.data)
      ? response.data
      : response.data.items ?? [];
    return items.map((item, index) =>
      mapBackendVersionItem(item, searchId, index),
    );
  } catch (error) {
    if (error instanceof ApiError && error.status === 404 && currentDossier) {
      return [buildCurrentVersionItem(currentDossier)];
    }
    throw error;
  }
}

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
    const { getMockDossierLifecycleStatus } = await import(
      './mock-search-events'
    );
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
