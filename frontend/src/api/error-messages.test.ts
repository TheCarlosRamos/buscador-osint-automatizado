import { describe, expect, it } from 'vitest';

import { ApiError } from './errors';
import {
  getApiErrorCode,
  getLoginErrorMessage,
  getSearchErrorMessage,
} from './error-messages';

function apiError(status: number | null, details: unknown): ApiError {
  return new ApiError({
    message: String(status),
    status,
    code: status === null ? 'NETWORK_ERROR' : `HTTP_${status}`,
    endpoint: '/x',
    method: 'POST',
    retryable: status === null || status >= 500,
    details,
  });
}

describe('getApiErrorCode', () => {
  it('reads a bare-string detail code', () => {
    expect(getApiErrorCode(apiError(422, { detail: 'invalid_cpf' }))).toBe(
      'invalid_cpf',
    );
  });

  it('reads and unwraps a Pydantic validation-error list', () => {
    const code = getApiErrorCode(
      apiError(422, {
        detail: [
          { type: 'value_error', msg: 'Value error, at_least_one_search_term_required' },
        ],
      }),
    );
    expect(code).toBe('at_least_one_search_term_required');
  });

  it('returns null when the body carries no detail', () => {
    expect(getApiErrorCode(apiError(500, 'Internal Server Error'))).toBeNull();
    expect(getApiErrorCode(apiError(null, undefined))).toBeNull();
  });
});

describe('getSearchErrorMessage', () => {
  it('maps each domain code to its specific message', () => {
    expect(getSearchErrorMessage(apiError(422, { detail: 'invalid_inquiry_number' }))).toMatch(
      /NNNN\/AAAA/,
    );
    expect(getSearchErrorMessage(apiError(422, { detail: 'invalid_cpf' }))).toMatch(/CPF inválido/);
    expect(getSearchErrorMessage(apiError(429, { detail: 'rate_limit_exceeded' }))).toMatch(
      /limite de buscas simultâneas/,
    );
  });

  it('falls back to the generic 422 message for an unknown code', () => {
    expect(getSearchErrorMessage(apiError(422, { detail: 'something_new' }))).toMatch(
      /Algum campo é inválido/,
    );
  });

  it('uses transport-family messages for network and 5xx', () => {
    expect(getSearchErrorMessage(apiError(null, undefined))).toMatch(/Sem conexão/);
    expect(getSearchErrorMessage(apiError(503, undefined))).toMatch(/Falha temporária no servidor/);
  });

  it('falls back when the error is not an ApiError', () => {
    expect(getSearchErrorMessage(new Error('boom'))).toMatch(/Não foi possível iniciar a busca/);
  });
});

describe('getLoginErrorMessage', () => {
  it('maps auth codes to their messages', () => {
    expect(getLoginErrorMessage(apiError(401, { detail: 'invalid_credentials' }))).toMatch(
      /Credenciais inválidas/,
    );
    expect(getLoginErrorMessage(apiError(423, { detail: 'account_locked' }))).toMatch(
      /Conta bloqueada/,
    );
    expect(getLoginErrorMessage(apiError(403, { detail: 'account_disabled' }))).toMatch(
      /conta está desativada/,
    );
  });

  it('falls back to status mapping when no code is present', () => {
    expect(getLoginErrorMessage(apiError(401, null))).toMatch(/Credenciais inválidas/);
  });

  it('shows an offline message on a network error', () => {
    expect(getLoginErrorMessage(apiError(null, undefined))).toMatch(/Sem conexão/);
  });
});
