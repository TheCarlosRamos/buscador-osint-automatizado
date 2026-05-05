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

/**
 * #177 — audit-log viewer (SUPERVISOR + ADMINISTRATOR).
 *
 * The ``audit_logs`` table is partitioned + write-only by trigger
 * (migrations 0005 / 0006), so each row surfaced here is structurally
 * immutable. The frontend renders an "imutável" badge from the row's
 * presence alone — there is no per-row HMAC chain (that's a separate
 * hardening follow-up).
 */
export interface AuditLogItem {
  id: number;
  createdAt: string;
  actor: string;
  action: string;
  userId: number | null;
  userName: string | null;
  targetTable: string | null;
  targetId: string | null;
  sourceIp: string | null;
  userAgent: string | null;
  payload: Record<string, unknown>;
}

export interface AuditLogQuery {
  page: number;
  pageSize: number;
  action?: string;
  userId?: string;
  targetTable?: string;
  targetId?: string;
  dateFrom?: string;
  dateTo?: string;
}

export interface AuditLogListResponse {
  items: AuditLogItem[];
  total: number;
  page: number;
  pageSize: number;
}

/**
 * #178 — admin user management. Backend ``UserStatus`` enum:
 * ``ACTIVE | INACTIVE | SUSPENDED``. The admin page surfaces these
 * verbatim plus the lockout indicator (locked_until + failed_login_count).
 */
export type AdminUserStatus = 'active' | 'inactive' | 'suspended';

export interface AdminUserListItem {
  id: number;
  email: string;
  name: string;
  role: UserRole;
  status: AdminUserStatus;
  lastLoginAt: string | null;
  failedLoginCount: number;
  lockedUntil: string | null;
  teamId: number | null;
  createdAt: string;
}

export interface AdminUserListQuery {
  page: number;
  pageSize: number;
  email?: string;
  name?: string;
  role?: UserRole | '';
  status?: AdminUserStatus | '';
  teamId?: number;
}

export interface AdminUserListResponse {
  items: AdminUserListItem[];
  total: number;
  page: number;
  pageSize: number;
}

export interface CreateAdminUserRequest {
  name: string;
  email: string;
  plainPassword: string;
  role: UserRole;
  status?: AdminUserStatus;
}

export interface UpdateAdminUserStatusRequest {
  status: AdminUserStatus;
}

/**
 * #179 — scraper-health dashboard.
 *
 * Backend ``Source.health_status`` lifecycle: ``UNKNOWN`` →
 * ``ACTIVE`` (telemetry healthy) → ``DEGRADED`` (low success rate /
 * high latency) → ``BROKEN``. The state machine lives in
 * ``backend/src/fonte/service.update_telemetria_fonte``; surfaced
 * verbatim so the UI can colour-code without translation.
 */
export type ScraperHealthStatus =
  | 'UNKNOWN'
  | 'ACTIVE'
  | 'DEGRADED'
  | 'BROKEN';

export interface ScraperHealthItem {
  name: string;
  status: ScraperHealthStatus;
  successRate: number | null;
  avgLatencyMs: number | null;
  lastCheckAt: string | null;
  /** Currently always null — see follow-up issue (column not on Source yet). */
  lastFailureReason: string | null;
}

export interface ScraperHealthListResponse {
  items: ScraperHealthItem[];
}

/**
 * #189 — paginated per-source telemetry samples.
 *
 * The Beat job ``src.queue.tasks.sample_scraper_health`` writes one row
 * every 5 minutes; rows older than 90 days are pruned by
 * ``prune_scraper_health_history``. The history modal renders a sparkline
 * over a single page of samples (latest-first), so 1h ≈ 12 points at the
 * default page_size of 20.
 */
export interface ScraperHealthHistoryItem {
  sampledAt: string;
  status: ScraperHealthStatus;
  successRate: number | null;
  avgLatencyMs: number | null;
  lastFailureReason: string | null;
}

export interface ScraperHealthHistoryQuery {
  source: string;
  page: number;
  pageSize: number;
}

export interface ScraperHealthHistoryListResponse {
  items: ScraperHealthHistoryItem[];
  total: number;
  page: number;
  pageSize: number;
  source: string;
}
