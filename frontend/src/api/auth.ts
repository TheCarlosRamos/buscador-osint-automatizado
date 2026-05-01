import { apiClient } from './client';
import { apiRuntime } from './runtime';
import {
  mockAuthenticatedUser,
  mockTokenPair,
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
    return;
  }
  await apiClient.post<void>(apiRuntime.logoutEndpoint, {
    refresh_token: refreshToken,
  });
}

export async function getCurrentUser(): Promise<AuthenticatedUser> {
  if (apiRuntime.useMockApi) {
    await delay(apiRuntime.mockDelayMs);
    return mockAuthenticatedUser;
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
