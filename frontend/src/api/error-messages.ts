import { ApiError } from './errors';

/**
 * Issue #374 — error-code segmentation.
 *
 * The backend returns a stable, machine-readable code in the response
 * body's ``detail`` field (e.g. ``invalid_cpf``, ``account_locked``).
 * This module extracts that code and maps it — per screen context — to a
 * specific, actionable Portuguese message, so the UI stops collapsing
 * every failure into a single generic "tente novamente".
 *
 * Resolution order (most specific wins): backend code → HTTP status →
 * transport family (offline / 5xx) → screen fallback. New screens reuse
 * :func:`getApiErrorCode` + :func:`resolveErrorMessage` with their own
 * code/status maps.
 */

// Transport-level failures that carry no backend code.
const NETWORK_MESSAGE =
  'Sem conexão com o servidor. Verifique sua internet e tente novamente.';
const SERVER_MESSAGE =
  'Falha temporária no servidor. Tente novamente em instantes.';

/**
 * Pull the backend error code out of an :class:`ApiError`. FastAPI puts
 * it in the response body's ``detail`` — either a bare string (our
 * domain errors, e.g. ``"invalid_cpf"``) or, for schema-level 422s, an
 * array of ``{msg, ...}`` objects. Returns ``null`` when no body code is
 * present (the caller then falls back to status / transport family).
 */
export function getApiErrorCode(error: ApiError): string | null {
  const data = error.details;
  if (!data || typeof data !== 'object' || !('detail' in data)) {
    return null;
  }
  const detail = (data as { detail: unknown }).detail;
  if (typeof detail === 'string') {
    return detail;
  }
  // Pydantic / RequestValidationError: ``detail`` is a list of errors.
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0];
    if (first && typeof first === 'object' && 'msg' in first) {
      const msg = (first as { msg: unknown }).msg;
      if (typeof msg === 'string') {
        // Pydantic prefixes custom ValueErrors with "Value error, ".
        return msg.replace(/^Value error,\s*/i, '').trim();
      }
    }
  }
  return null;
}

interface ErrorMessageMaps {
  /** Backend ``detail`` code → message. Highest priority. */
  codeMap: Record<string, string>;
  /** HTTP status → message, used when no code matched. */
  statusMap?: Record<number, string>;
  /** Shown when nothing else matched. */
  fallback: string;
}

export function resolveErrorMessage(
  error: unknown,
  { codeMap, statusMap, fallback }: ErrorMessageMaps,
): string {
  if (!(error instanceof ApiError)) {
    return fallback;
  }
  const code = getApiErrorCode(error);
  if (code && code in codeMap) {
    // Safe: reading from a static, hand-authored message map by a key we
    // just confirmed is present (no write, no prototype-chain access).
    // eslint-disable-next-line security/detect-object-injection
    return codeMap[code];
  }
  if (error.status === null) {
    return NETWORK_MESSAGE;
  }
  if (statusMap && error.status in statusMap) {
    return statusMap[error.status];
  }
  if (error.status >= 500) {
    return SERVER_MESSAGE;
  }
  return fallback;
}

// --- Search creation (POST /api/searches) ---------------------------------

const SEARCH_ERROR_MESSAGES: Record<string, string> = {
  invalid_inquiry_number:
    'Número do inquérito inválido. Use o formato NNNN/AAAA (ex.: 1234/2026).',
  invalid_cpf: 'CPF inválido. Confira os dígitos informados.',
  at_least_one_search_term_required:
    'Informe ao menos um CPF ou critério de busca.',
  rate_limit_exceeded:
    'Você atingiu o limite de buscas simultâneas. Aguarde uma concluir.',
};

export function getSearchErrorMessage(error: unknown): string {
  return resolveErrorMessage(error, {
    codeMap: SEARCH_ERROR_MESSAGES,
    statusMap: {
      422: 'Algum campo é inválido. Revise e tente novamente.',
      429: SEARCH_ERROR_MESSAGES.rate_limit_exceeded,
    },
    fallback: 'Não foi possível iniciar a busca. Tente novamente em instantes.',
  });
}

// --- Login (POST /api/auth/login) -----------------------------------------

const LOGIN_ERROR_MESSAGES: Record<string, string> = {
  invalid_credentials: 'Credenciais inválidas. Verifique seu e-mail e senha.',
  account_locked:
    'Conta bloqueada após várias tentativas. Aguarde 15 minutos e tente novamente.',
  account_disabled: 'Sua conta está desativada. Procure o administrador do sistema.',
};

export function getLoginErrorMessage(error: unknown): string {
  return resolveErrorMessage(error, {
    codeMap: LOGIN_ERROR_MESSAGES,
    statusMap: {
      401: LOGIN_ERROR_MESSAGES.invalid_credentials,
      403: LOGIN_ERROR_MESSAGES.account_disabled,
      423: LOGIN_ERROR_MESSAGES.account_locked,
    },
    fallback: 'Falha inesperada ao tentar autenticar. Tente novamente.',
  });
}
