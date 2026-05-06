function parseBoolean(value: string | undefined, fallback: boolean): boolean {
  if (value === undefined) {
    return fallback;
  }

  return ['1', 'true', 'yes', 'on'].includes(value.trim().toLowerCase());
}

function parseNumber(value: string | undefined, fallback: number): number {
  if (value === undefined) {
    return fallback;
  }

  const parsedValue = Number(value);
  return Number.isFinite(parsedValue) ? parsedValue : fallback;
}

export const apiRuntime = {
  baseUrl: import.meta.env.VITE_API_URL?.trim() || '/api',
  useMockApi: parseBoolean(
    import.meta.env.VITE_USE_MOCK_API,
    import.meta.env.DEV,
  ),
  /** Lista de dossiês vazia no mock (telas “Ainda não há dossiês”). */
  mockEmptyDossiers: parseBoolean(
    import.meta.env.VITE_MOCK_EMPTY_DOSSIERS,
    false,
  ),
  refreshEndpoint:
    import.meta.env.VITE_AUTH_REFRESH_ENDPOINT?.trim() || '/auth/refresh',
  loginEndpoint:
    import.meta.env.VITE_AUTH_LOGIN_ENDPOINT?.trim() || '/auth/login',
  logoutEndpoint:
    import.meta.env.VITE_AUTH_LOGOUT_ENDPOINT?.trim() || '/auth/logout',
  meEndpoint: import.meta.env.VITE_AUTH_ME_ENDPOINT?.trim() || '/auth/me',
  adminResetPasswordEndpoint:
    import.meta.env.VITE_AUTH_ADMIN_RESET_PASSWORD_ENDPOINT?.trim() ||
    '/auth/admin/reset-password',
  timeoutMs: parseNumber(import.meta.env.VITE_API_TIMEOUT_MS, 10_000),
  mockDelayMs: parseNumber(import.meta.env.VITE_MOCK_API_DELAY_MS, 250),
  inactivityTimeoutMs: parseNumber(
    import.meta.env.VITE_INACTIVITY_TIMEOUT_MS,
    30 * 60 * 1000,
  ),
} as const;

/**
 * Mock-only URL flag readers (issue #15 visual regression infra).
 *
 * Both `?empty=1` and `?downloadError=forbidden|gone` are honoured exclusively
 * when ``apiRuntime.useMockApi=true`` so they are no-ops in production builds
 * that talk to the real backend. They keep Playwright on a single preview
 * server (one ``vite build``) instead of forking ``webServer`` configs per
 * scenario.
 */
export function readMockEmptyDossiersFlag(): boolean {
  if (!apiRuntime.useMockApi) {
    return false;
  }
  if (apiRuntime.mockEmptyDossiers) {
    return true;
  }
  if (typeof window === 'undefined') {
    return false;
  }
  return new URLSearchParams(window.location.search).get('empty') === '1';
}

export type MockDownloadErrorKind = 'forbidden' | 'gone' | null;

export function readMockDownloadErrorFlag(): MockDownloadErrorKind {
  if (!apiRuntime.useMockApi) {
    return null;
  }
  if (typeof window === 'undefined') {
    return null;
  }
  const value = new URLSearchParams(window.location.search).get(
    'downloadError',
  );
  return value === 'forbidden' || value === 'gone' ? value : null;
}
