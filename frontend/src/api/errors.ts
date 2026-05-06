import axios from 'axios';

function getErrorMessageByStatus(status: number | null): string {
  if (status === 401) {
    return 'Sessao expirada. A autenticacao precisa ser renovada.';
  }

  if (status === 403) {
    return 'Acesso negado para este recurso.';
  }

  if (status !== null && status >= 500) {
    return 'Falha temporaria no backend. Tente novamente em instantes.';
  }

  return 'Falha na comunicacao com a API.';
}

export class ApiError extends Error {
  readonly status: number | null;
  readonly code: string;
  readonly endpoint: string | null;
  readonly method: string | null;
  readonly retryable: boolean;
  readonly details: unknown;

  constructor(options: {
    message: string;
    status: number | null;
    code: string;
    endpoint: string | null;
    method: string | null;
    retryable: boolean;
    details: unknown;
  }) {
    super(options.message);
    this.name = 'ApiError';
    this.status = options.status;
    this.code = options.code;
    this.endpoint = options.endpoint;
    this.method = options.method;
    this.retryable = options.retryable;
    this.details = options.details;
  }
}

/**
 * Issue #155 — distinguishes RBAC-denied dossier access from "not found".
 * Thrown by ``getDossierById`` when the backend returns 403 so the detail
 * page can render a dedicated message ("você não tem permissão") instead
 * of the generic "não encontrado" used for 404.
 */
export class DossierForbiddenError extends ApiError {
  constructor(options: {
    endpoint: string | null;
    method: string | null;
    details: unknown;
  }) {
    super({
      message: 'Você não tem permissão para visualizar este dossiê.',
      status: 403,
      code: 'DOSSIER_FORBIDDEN',
      endpoint: options.endpoint,
      method: options.method,
      retryable: false,
      details: options.details,
    });
    this.name = 'DossierForbiddenError';
  }
}

/**
 * Issue #154 — backend returned 410 Gone for a dossier-PDF download
 * because the MinIO object is missing (head_object 404). Distinct from
 * 404 (dossier metadata also missing) and 403 (RBAC) so the UI can
 * surface a dedicated "arquivo expirou ou não está mais disponível"
 * message.
 */
export class DossierDownloadGoneError extends ApiError {
  constructor(options: {
    endpoint: string | null;
    method: string | null;
    details: unknown;
  }) {
    super({
      message: 'O PDF deste dossiê expirou ou não está mais disponível.',
      status: 410,
      code: 'DOSSIER_DOWNLOAD_GONE',
      endpoint: options.endpoint,
      method: options.method,
      retryable: false,
      details: options.details,
    });
    this.name = 'DossierDownloadGoneError';
  }
}

export function normalizeApiError(error: unknown): ApiError {
  if (error instanceof ApiError) {
    return error;
  }

  if (axios.isAxiosError(error)) {
    const status = error.response?.status ?? null;
    const method = error.config?.method?.toUpperCase() ?? null;
    const endpoint = error.config?.url ?? null;

    return new ApiError({
      message: getErrorMessageByStatus(status),
      status,
      code:
        error.code || (status !== null ? `HTTP_${status}` : 'NETWORK_ERROR'),
      endpoint,
      method,
      retryable: status === null || status >= 500,
      details: error.response?.data ?? error.message,
    });
  }

  if (error instanceof Error) {
    return new ApiError({
      message: error.message,
      status: null,
      code: 'UNEXPECTED_ERROR',
      endpoint: null,
      method: null,
      retryable: false,
      details: error,
    });
  }

  return new ApiError({
    message: 'Falha inesperada na comunicacao com a API.',
    status: null,
    code: 'UNEXPECTED_ERROR',
    endpoint: null,
    method: null,
    retryable: false,
    details: error,
  });
}
