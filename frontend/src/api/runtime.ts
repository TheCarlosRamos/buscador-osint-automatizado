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
