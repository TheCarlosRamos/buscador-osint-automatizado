import axios, { AxiosHeaders, type InternalAxiosRequestConfig } from 'axios';

import { ApiError, normalizeApiError } from './errors';
import { mockSessionTokens } from './mock-data';
import { apiRuntime } from './runtime';
import { clearTokens, setTokens, tokenStore } from './token-store';
import type { TokenPair } from './types';

const contentTypeHeader = { 'Content-Type': 'application/json' };

const refreshTransport = axios.create({
  baseURL: apiRuntime.baseUrl,
  timeout: apiRuntime.timeoutMs,
  headers: contentTypeHeader,
});

export const apiClient = axios.create({
  baseURL: apiRuntime.baseUrl,
  timeout: apiRuntime.timeoutMs,
  headers: contentTypeHeader,
});

let refreshPromise: Promise<TokenPair> | null = null;

function delay(milliseconds: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, milliseconds);
  });
}

function shouldTryRefreshToken(config: InternalAxiosRequestConfig): boolean {
  const requestUrl = config.url?.split('?')[0] ?? '';
  return requestUrl !== apiRuntime.refreshEndpoint;
}

interface RefreshApiResponse {
  access_token: string;
  refresh_token: string;
  token_type: 'bearer';
  expires_in: number;
}

async function refreshSessionTokens(): Promise<TokenPair> {
  if (apiRuntime.useMockApi) {
    await delay(apiRuntime.mockDelayMs);
    return {
      accessToken: mockSessionTokens.accessToken,
      refreshToken: mockSessionTokens.refreshToken,
      tokenType: 'bearer',
      expiresIn: 15 * 60,
    };
  }

  const refreshToken = tokenStore.refreshToken;
  if (!refreshToken) {
    throw new ApiError({
      message: 'Nao ha refresh token salvo para renovar a sessao.',
      status: 401,
      code: 'MISSING_REFRESH_TOKEN',
      endpoint: apiRuntime.refreshEndpoint,
      method: 'POST',
      retryable: false,
      details: null,
    });
  }

  const response = await refreshTransport.post<RefreshApiResponse>(
    apiRuntime.refreshEndpoint,
    {
      refresh_token: refreshToken,
    },
  );

  return {
    accessToken: response.data.access_token,
    refreshToken: response.data.refresh_token,
    tokenType: response.data.token_type,
    expiresIn: response.data.expires_in,
  };
}

apiClient.interceptors.request.use((config) => {
  config.headers = AxiosHeaders.from(config.headers);
  const accessToken = tokenStore.accessToken;

  if (accessToken) {
    config.headers.set('Authorization', `Bearer ${accessToken}`);
  }

  config.headers.set('X-Requested-With', 'XMLHttpRequest');

  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  async (error: unknown) => {
    const normalizedError = normalizeApiError(error);
    const originalConfig =
      axios.isAxiosError(error) && error.config
        ? (error.config as InternalAxiosRequestConfig & { _retry?: boolean })
        : null;

    if (
      normalizedError.status === 401 &&
      originalConfig !== null &&
      originalConfig._retry !== true &&
      shouldTryRefreshToken(originalConfig)
    ) {
      originalConfig._retry = true;

      try {
        if (refreshPromise === null) {
          refreshPromise = refreshSessionTokens().finally(() => {
            refreshPromise = null;
          });
        }

        const tokens = await refreshPromise;
        setTokens(tokens);
        originalConfig.headers = AxiosHeaders.from(originalConfig.headers);
        originalConfig.headers.set(
          'Authorization',
          `Bearer ${tokens.accessToken}`,
        );

        return apiClient.request(originalConfig);
      } catch {
        clearTokens();
      }
    }

    return Promise.reject(normalizedError);
  },
);
