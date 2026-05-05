import type { AuthenticatedUser, HealthSnapshot, TokenPair } from './types';

/**
 * MOCK: dados de exemplo
 *
 * Quando o backend estiver pronto:
 * 1. Remover este arquivo
 * 2. Em client.ts: implementar fluxo real de POST /auth/refresh com credenciais
 * 3. Em health.ts: mudar VITE_USE_MOCK_API=false para chamar endpoint real
 * 4. Atualizar integration-map.ts: marcar endpoints como "real"
 */

export const mockSessionTokens = {
  accessToken: 'mock-access-token',
  refreshToken: 'mock-refresh-token',
} as const;

export const mockTokenPair: TokenPair = {
  accessToken: 'mock-access-token',
  refreshToken: 'mock-refresh-token',
  tokenType: 'bearer',
  expiresIn: 15 * 60,
};

/**
 * Mock user registry — one record per role, keyed by the e-mail typed at the
 * login form. Issue #15 introduces multiple mock identities so Playwright can
 * exercise the RBAC list-scope (INVESTIGATOR sees only own; SUPERVISOR + ADMIN
 * see all) without standing up a real backend.
 *
 * The legacy ``admin@pcdf.example.com`` login keeps mapping to the existing
 * administrator record so existing screenshot baselines and unit tests don't
 * shift.
 */
export const MOCK_USERS_BY_LOGIN_EMAIL: Readonly<
  Record<string, AuthenticatedUser>
> = {
  'admin@pcdf.example.com': {
    id: 1,
    email: 'admin@pcdf.test',
    name: 'Administrador Mock',
    role: 'ADMINISTRATOR',
  },
  'investigator@pcdf.example.com': {
    id: 2,
    email: 'investigator@pcdf.test',
    name: 'Investigador Mock',
    role: 'INVESTIGATOR',
  },
  'supervisor@pcdf.example.com': {
    id: 3,
    email: 'supervisor@pcdf.test',
    name: 'Supervisor Mock',
    role: 'SUPERVISOR',
  },
};

const DEFAULT_MOCK_USER: AuthenticatedUser =
  MOCK_USERS_BY_LOGIN_EMAIL['admin@pcdf.example.com'];

/**
 * Module-scoped pointer to whichever mock user "logged in" most recently.
 * ``null`` until a ``login()`` call sets it; callers of ``getCurrentMockUser``
 * fall back to the administrator so unit tests that exercise
 * ``getCurrentUser`` without first calling ``login`` keep the previous
 * single-user behaviour.
 */
let currentMockUserId: number | null = null;

export function selectMockUserByLoginEmail(email: string): AuthenticatedUser {
  return (
    MOCK_USERS_BY_LOGIN_EMAIL[email.trim().toLowerCase()] ?? DEFAULT_MOCK_USER
  );
}

export function setCurrentMockUserId(id: number | null): void {
  currentMockUserId = id;
}

export function getCurrentMockUser(): AuthenticatedUser {
  if (currentMockUserId === null) {
    return DEFAULT_MOCK_USER;
  }
  const found = Object.values(MOCK_USERS_BY_LOGIN_EMAIL).find(
    (u) => u.id === currentMockUserId,
  );
  return found ?? DEFAULT_MOCK_USER;
}

/** Backwards-compat alias — preserves imports in existing tests. */
export const mockAuthenticatedUser: AuthenticatedUser = DEFAULT_MOCK_USER;

export function createMockHealthSnapshot(): HealthSnapshot {
  return {
    service: 'buscador-osint-api',
    status: 'ok',
    timestamp: new Date().toISOString(),
    version: 'mock',
    transportMode: 'mock',
    source: 'mock',
    description:
      'Resposta simulada da camada HTTP enquanto o backend e o proxy ainda nao estao prontos.',
  };
}
