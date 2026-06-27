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
export type DossierStatus = 'completed' | 'in_progress' | 'failed' | 'approved';

export type SourceConsultStatus = 'success' | 'failed' | 'skipped' | 'pending';

export interface DossierEvidenceItem {
  id: string;
  title: string;
  sha256: string;
  sourceUrl?: string;
  contentType?: string;
  previewUrl?: string;
  createdAt?: string;
  /**
   * Issue #232 — every Person id linked to this Evidence via the
   * ``evidence_persons`` join table the ETL load stage writes.
   * Empty array when the run produced no persons or for legacy rows
   * (pre-#232). The dossier-detail page renders evidence grouped
   * under the persons in this list; ``Evidence.person_id`` (the
   * single-valued primary anchor from #222) remains the lead.
   */
  personIds: string[];
}

export interface DossierEntityField {
  label: string;
  value: string;
}

export interface DossierCollectionResultItem {
  id: string;
  sourceName: string;
  status: SourceConsultStatus;
  title: string;
  subtitle?: string;
  summaryFields: DossierEntityField[];
  technicalData: Record<string, unknown>;
  personIds: string[];
  collectedAt?: string;
}

export interface DossierSourceItem {
  id: string;
  name: string;
  status: SourceConsultStatus;
  detail?: string;
}

export interface DossierDetail {
  id: string;
  searchId: number;
  createdAt: string;
  inquiryNumber: string;
  searchTerms: string[];
  status: DossierStatus;
  sha256?: string;
  createdByAgentName: string;
  isLatestVersion: boolean;
  versionNumber?: number;
  parentDossierId?: string | null;
  evidenceItems: DossierEvidenceItem[];
  collectionResults: DossierCollectionResultItem[];
  sources: DossierSourceItem[];
  /**
   * Issue #220 — ETL-resolved persons for the dossier's parent search.
   * Always present (empty when the search produced no Person rows).
   * Reuses ``PersonResult`` so :func:`PersonResultsList` mounts on this
   * page identically to ``SearchProgressPage``.
   */
  persons: PersonResult[];
}

export interface DossierVersionHistoryItem {
  id: string;
  searchId: number;
  versionNumber: number;
  status: DossierStatus;
  isLatestVersion: boolean;
  createdAt: string;
  createdByAgentName: string;
  sha256?: string;
  sizeBytes?: number;
  parentDossierId?: string | null;
  revisionJustification?: string;
  omittedEvidenceCount: number;
  omittedResultCount: number;
}

export interface DossierListItem {
  id: string;
  versionNumber?: number;
  isLatestVersion?: boolean;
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
  | 'failed'
  | 'approved';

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
 * (migrations 0005 / 0006), so each row is structurally immutable.
 * The ``row_hash`` / ``prev_hash`` fields support cryptographic verification of the
 * global chain via ``POST /api/audit-logs/verify-chain`` (not inferred per row in the grid).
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
  rowHash: string;
  prevHash: string;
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

/** Response from ``POST /api/audit-logs/verify-chain`` (#183). */
export interface VerifyHashChainResult {
  isValid: boolean;
  message: string;
  rowsVerified: number;
  tamperingDetails: string | null;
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
  lastFailureReason: string | null;
  totalAttempts: number;
  /**
   * #400 — whether this source needs a residential egress proxy. When true
   * and ``proxyPoolConfigured`` (below) is false, the source silently returns
   * nothing in production; the dashboard renders a "Sem proxy" warning chip.
   */
  proxyRequired: boolean;
}

export interface ScraperHealthListResponse {
  items: ScraperHealthItem[];
  /**
   * Egress-anonymity status flags (#337). Optional: older backends and the
   * mock layer may omit them, in which case the dashboard shows no banner.
   */
  anonymityRequired?: boolean;
  proxyPoolConfigured?: boolean;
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

/**
 * Issues #14 / #63 / #64 — investigator workflow.
 *
 * Backend ``CreateSearchRequest`` (``backend/src/orchestration/schemas.py``)
 * accepts CPF as optional alongside structured criteria; the at-least-one
 * rule is enforced server-side and on the form. Criteria types we emit
 * from the form: ``name | email | phone | alias`` (CPF lives at the top
 * level when supplied; the orchestrator normalises both into structured
 * criterion rows downstream).
 */
export type SearchCriterionType = 'cpf' | 'name' | 'email' | 'phone' | 'alias';

export interface SearchCriterionInput {
  criterionType: SearchCriterionType;
  criterionValue: string;
}

export interface CreateSearchRequest {
  inquiryNumber: string;
  cpf?: string;
  criterios: SearchCriterionInput[];
}

export interface SearchAcceptedResponse {
  searchId: number;
  statusUrl: string;
  streamUrl: string;
  inFlight: number | null;
}

/**
 * Per-scraper status keys come from Redis (``task:{search_id}:status:{name}``)
 * once the worker tier (#21) wires them. Today the dict is usually empty
 * and the Progress Page hydrates scraper cards from SSE
 * ``SCRAPER_*`` events instead. Status casing matches the Redis schema.
 */
export type ScraperRunStatus = 'PENDING' | 'RUNNING' | 'SUCCESS' | 'FAILURE';

export interface SearchWorkerStatus {
  status: ScraperRunStatus;
  resultCount?: number;
  error?: string;
  [key: string]: unknown;
}

export interface SearchAuditTrailItem {
  action: string;
  actor: string;
  createdAt: string;
  payload: Record<string, unknown>;
}

export interface SearchStatusResponse {
  searchId: number;
  status: SearchStatus;
  fetchedAt: string;
  workers: Record<string, SearchWorkerStatus>;
  auditTrail: SearchAuditTrailItem[];
}

/**
 * Search-results aggregated payload (``GET /api/searches/{id}/results``).
 * Backend returns the dossier-prep dict from
 * :func:`src.dossier.preparar_dados_para_relatorio` plus a ``status``
 * field. We surface the per-source counts the page renders as a list;
 * the deep fields are passed through as ``Record<string, unknown>``
 * so existing payload shape changes don't break the type.
 */
export interface SearchResultsSourceSummary {
  name: string;
  resultCount: number;
  status: SourceConsultStatus;
}

export interface SearchResultsResponse {
  searchId: number;
  status: SearchStatus;
  sources: SearchResultsSourceSummary[];
  totalResults: number;
  /**
   * Issue #56 — entities extracted by the ETL pipeline + their
   * confidence scores (0.0–1.0). Always present (empty array when no
   * persons have been resolved yet). The default order is by
   * confidence_score DESC so the UI's default sort matches the API
   * order with no client-side resort.
   */
  persons: PersonResult[];
  raw: Record<string, unknown>;
}

/**
 * Issue #56 — one row in the entities-extracted list rendered by
 * :func:`PersonResultsList` on :func:`SearchProgressPage`.
 *
 * Backend wire shape uses snake_case + numeric confidence; we map at
 * the API boundary in :mod:`api/searches.ts` so the UI consumes only
 * camelCase. ``confidenceScore`` is a plain JS number in [0.0, 1.0].
 */
export interface PersonResult {
  id: number;
  fullName: string;
  firstName: string | null;
  surname: string | null;
  aliases: string[];
  phones: string[];
  emails: string[];
  addresses: string[];
  /** [0.0, 1.0]; UI bands at 0.40 and 0.70 — see ``PersonConfidenceBadge``. */
  confidenceScore: number;
  /**
   * Issue #221 — names of the scrapers that contributed to this
   * person's confidence score (e.g. ``['dodf', 'jusbrasil']``). Empty
   * array when the row never accumulated source attribution. LGPD:
   * scraper *names* only — never raw URLs or scraped content.
   */
  sources: string[];
  createdAt: string;
}

/** RF05 §3 — dossier classification, mirrored from the backend enum. */
export type DossierClassification =
  | 'PUBLIC'
  | 'RESTRICTED'
  | 'CONFIDENTIAL'
  | 'SECRET';

export interface CreateDossierRequest {
  searchId: number;
  classification: DossierClassification;
}

export interface DossierAcceptedResponse {
  searchId: number;
  statusUrl: string;
  streamUrl: string;
}

export interface ReviseDossierRequest {
  searchId: number;
  dossierId: string;
  justification: string;
  excludedEvidenceIds: string[];
  excludedResultIds: string[];
}

export interface DossierRevisionAcceptedResponse {
  searchId: number;
  dossierId: string;
  revisedFromDossierId: string;
  statusUrl: string;
  streamUrl: string;
}

/**
 * Polling fallback for dossier creation —
 * ``GET /api/dossiers/{search_id}/status``. The state field is the
 * lifecycle, distinct from :type:`DossierStatus` (which is the list-page
 * status enum). ``pending`` means the worker hasn't started; ``draft``
 * means in-progress; ``final`` means the PDF is ready and ``dossierId``
 * is populated.
 */
export type DossierLifecycleState = 'pending' | 'draft' | 'final' | 'revoked';

export interface DossierLifecycleStatusResponse {
  searchId: number;
  state: DossierLifecycleState;
  dossierId: number | null;
  classification: DossierClassification | null;
  sha256: string | null;
  createdAt: string | null;
}

/**
 * SSE event types — mirrored from ``backend/src/events/__init__.py``.
 * The progress page uses these to drive its scraper-status map and to
 * detect dossier completion without polling.
 */
export type SearchEventType =
  | 'SEARCH_STARTED'
  | 'SEARCH_COMPLETED'
  | 'SEARCH_FAILED'
  | 'SCRAPER_STARTED'
  | 'SCRAPER_COMPLETED'
  | 'SCRAPER_FAILED'
  | 'ETL_STARTED'
  | 'ETL_COMPLETED'
  | 'ETL_FAILED'
  | 'DOSSIER_GENERATION_STARTED'
  | 'DOSSIER_GENERATION_PROGRESS'
  | 'DOSSIER_GENERATION_COMPLETED'
  | 'DOSSIER_GENERATION_FAILED';

export interface SearchEvent {
  eventType: SearchEventType;
  searchId: number;
  dossierId?: number | null;
  timestamp: string;
  userId?: number;
  details: Record<string, unknown>;
}

/**
 * Issue #216 — `/inqueritos` list page + `GET /api/inquiries` route.
 *
 * Backend ``Inquiry.status`` lifecycle is allow-listed in
 * ``backend/src/investigacao/service._INQUIRY_STATUSES`` —
 * ``open | closed | suspended``. Surfaced verbatim so the UI badge
 * computes labels client-side without translation.
 */
export type InquiryStatus = 'open' | 'closed' | 'suspended';

export interface InquiryListItem {
  id: number;
  /** Canonical inquiry code, PCDF format ``NNNN/AAAA``, e.g. ``1234/2026``. */
  code: string;
  status: InquiryStatus;
  createdAt: string;
  /**
   * Display name of the user holding ``Inquiry.responsible_agent_id``.
   * ``null`` for inquiries created implicitly via #214 (no agent
   * assigned yet).
   */
  responsibleAgentName: string | null;
  /** ``YYYY-MM-DD`` (no time component); ``null`` when unset. */
  deadline: string | null;
  classification: string | null;
  linkedSearchCount: number;
}

export interface InquiryListQuery {
  page: number;
  pageSize: number;
  sortDirection: 'asc' | 'desc';
  dateFrom?: string;
  dateTo?: string;
  /** Substring match against ``Inquiry.code`` (case-insensitive). */
  code?: string;
  status?: InquiryStatus | '';
}

export interface InquiryListResponse {
  items: InquiryListItem[];
  total: number;
  page: number;
  pageSize: number;
}
