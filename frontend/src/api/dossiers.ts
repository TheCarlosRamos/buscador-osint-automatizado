import { apiClient } from './client';
import {
  ApiError,
  DossierDownloadGoneError,
  DossierForbiddenError,
} from './errors';
import { apiRuntime } from './runtime';
import type {
  DossierDetail,
  DossierListItem,
  DossierListQuery,
  DossierListResponse,
  DossierStatus,
} from './types';

async function loadMockCatalog(): Promise<DossierDetail[]> {
  if (apiRuntime.mockEmptyDossiers) {
    return [];
  }
  const mod = await import('./mock-dossiers-data');
  return mod.MOCK_DOSSIER_DETAILS;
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

interface DossiersApiListEnvelope {
  items: DossierListItem[];
  total: number;
  page: number;
  page_size: number;
}

function mapRealListEnvelope(
  data: DossiersApiListEnvelope,
): DossierListResponse {
  return {
    items: data.items,
    total: data.total,
    page: data.page,
    pageSize: data.page_size,
  };
}

export async function listDossiers(
  query: DossierListQuery,
): Promise<DossierListResponse> {
  if (apiRuntime.useMockApi) {
    await mockDelay();
    const catalog = await loadMockCatalog();
    return applyDossierListQuery(catalog, query);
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
    return catalog.find((d) => d.id === id) ?? null;
  }

  try {
    const response = await apiClient.get<DossierDetail>(`/dossiers/${id}`);
    return response.data;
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
    // the real backend in practice.
    await new Promise((resolve) => window.setTimeout(resolve, apiRuntime.mockDelayMs));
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
