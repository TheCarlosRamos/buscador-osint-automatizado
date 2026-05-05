import { apiClient } from './client';
import { apiRuntime } from './runtime';
import {
  getCurrentMockUser,
  mockTokenPair,
  selectMockUserByLoginEmail,
  setCurrentMockUserId,
} from './mock-data';
import type {
  AdminResetPasswordRequest,
  AuthenticatedUser,
  AuthenticatedUserApiResponse,
  LoginRequest,
  TokenPair,
  TokenPairApiResponse,
} from './types';

function delay(milliseconds: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, milliseconds);
  });
}

function mapTokenPair(payload: TokenPairApiResponse): TokenPair {
  return {
    accessToken: payload.access_token,
    refreshToken: payload.refresh_token,
    tokenType: payload.token_type,
    expiresIn: payload.expires_in,
  };
}

export async function login(body: LoginRequest): Promise<TokenPair> {
  if (apiRuntime.useMockApi) {
    await delay(apiRuntime.mockDelayMs);
    // Issue #15 — set the active mock user from the e-mail the form posted
    // so subsequent ``getCurrentUser`` / ``listDossiers`` calls behave as
    // if that role logged in. Unknown e-mails fall back to the legacy
    // ``mockAuthenticatedUser`` (administrator).
    const selected = selectMockUserByLoginEmail(body.email);
    setCurrentMockUserId(selected.id);
    return mockTokenPair;
  }
  const response = await apiClient.post<TokenPairApiResponse>(
    apiRuntime.loginEndpoint,
    body,
  );
  return mapTokenPair(response.data);
}

export async function logout(refreshToken: string): Promise<void> {
  if (apiRuntime.useMockApi) {
    await delay(apiRuntime.mockDelayMs);
    setCurrentMockUserId(null);
    return;
  }
  await apiClient.post<void>(apiRuntime.logoutEndpoint, {
    refresh_token: refreshToken,
  });
}

export async function getCurrentUser(): Promise<AuthenticatedUser> {
  if (apiRuntime.useMockApi) {
    await delay(apiRuntime.mockDelayMs);
    return getCurrentMockUser();
  }
  const response = await apiClient.get<AuthenticatedUserApiResponse>(
    apiRuntime.meEndpoint,
  );
  return response.data;
}

export async function adminResetPassword(
  body: AdminResetPasswordRequest,
): Promise<void> {
  if (apiRuntime.useMockApi) {
    await delay(apiRuntime.mockDelayMs);
    return;
  }
  await apiClient.post<void>(apiRuntime.adminResetPasswordEndpoint, {
    target_user_id: body.targetUserId,
    new_password: body.newPassword,
    admin_password_confirmation: body.adminPasswordConfirmation,
  });
}
