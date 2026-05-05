export type TransportMode = 'mock' | 'real';

export interface HealthApiResponse {
  service: string;
  status: 'ok' | 'degraded' | 'error';
  timestamp: string;
  version?: string;
}

export interface HealthSnapshot extends HealthApiResponse {
  transportMode: TransportMode;
  source: TransportMode;
  description: string;
}

export type UserRole = 'INVESTIGATOR' | 'SUPERVISOR' | 'ADMINISTRATOR';

export interface LoginRequest {
  email: string;
  password: string;
}

export interface TokenPair {
  accessToken: string;
  refreshToken: string;
  tokenType: 'bearer';
  expiresIn: number;
}

export interface AuthenticatedUser {
  id: number;
  email: string;
  name: string;
  role: UserRole;
}

export interface AdminResetPasswordRequest {
  targetUserId: number;
  newPassword: string;
  adminPasswordConfirmation: string;
}

export interface TokenPairApiResponse {
  access_token: string;
  refresh_token: string;
  token_type: 'bearer';
  expires_in: number;
}

export interface AuthenticatedUserApiResponse {
  id: number;
  email: string;
  name: string;
  role: UserRole;
}

/** RF05 — listagem e acesso a dossiês gerados */
export type DossierStatus = 'completed' | 'in_progress' | 'failed';

export type SourceConsultStatus = 'success' | 'failed' | 'skipped' | 'pending';

export interface DossierEvidenceItem {
  id: string;
  title: string;
  sha256: string;
}

export interface DossierSourceItem {
  id: string;
  name: string;
  status: SourceConsultStatus;
  detail?: string;
}

export interface DossierDetail {
  id: string;
  createdAt: string;
  inquiryNumber: string;
  searchTerms: string[];
  status: DossierStatus;
  createdByAgentName: string;
  evidenceItems: DossierEvidenceItem[];
  sources: DossierSourceItem[];
}

export interface DossierListItem {
  id: string;
  createdAt: string;
  inquiryNumber: string;
  searchTerms: string[];
  status: DossierStatus;
  createdByAgentName: string;
}

export type DossierSortDirection = 'desc' | 'asc';

export interface DossierListQuery {
  page: number;
  pageSize: number;
  sortDirection: DossierSortDirection;
  dateFrom?: string;
  dateTo?: string;
  inquiryNumber?: string;
  searchTerms?: string;
  textSearch?: string;
  status?: DossierStatus | '';
}

export interface DossierListResponse {
  items: DossierListItem[];
  total: number;
  page: number;
  pageSize: number;
}

/**
 * #176 — investigator's own searches list.
 *
 * Backend ``Search.status`` lifecycle: ``running`` → ``dispatched`` →
 * (``completed`` | ``partial`` | ``failed``). Surfaced verbatim so the
 * UI can render a status badge per row; the user-facing label is
 * computed in the page component, not here.
 */
export type SearchStatus =
  | 'running'
  | 'dispatched'
  | 'completed'
  | 'partial'
  | 'failed';

export interface SearchListItem {
  id: number;
  inquiryNumber: string;
  searchTerms: string[];
  status: SearchStatus;
  createdAt: string;
  createdByAgentName: string;
  /** Populated when a dossier exists for the search; deep-link target. */
  dossierId: number | null;
}

export interface SearchListQuery {
  page: number;
  pageSize: number;
  sortDirection: 'asc' | 'desc';
  dateFrom?: string;
  dateTo?: string;
  inquiryNumber?: string;
  status?: SearchStatus | '';
}

export interface SearchListResponse {
  items: SearchListItem[];
  total: number;
  page: number;
  pageSize: number;
}
