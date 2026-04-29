import { beforeEach, describe, expect, it, vi } from 'vitest';

const { getMock, postMock } = vi.hoisted(() => ({
  getMock: vi.fn(),
  postMock: vi.fn(),
}));

vi.mock('./client', () => ({
  apiClient: {
    get: getMock,
    post: postMock,
  },
}));

vi.mock('./runtime', () => ({
  apiRuntime: {
    useMockApi: true,
    loginEndpoint: '/auth/login',
    logoutEndpoint: '/auth/logout',
    meEndpoint: '/auth/me',
    adminResetPasswordEndpoint: '/auth/admin/reset-password',
    mockDelayMs: 0,
  },
}));

import {
  adminResetPassword,
  getCurrentUser,
  login,
  logout,
} from './auth';
import { apiRuntime } from './runtime';
import { mockAuthenticatedUser, mockTokenPair } from './mock-data';

const mutableRuntime = apiRuntime as unknown as { useMockApi: boolean };

describe('auth api', () => {
  beforeEach(() => {
    getMock.mockReset();
    postMock.mockReset();
    mutableRuntime.useMockApi = true;
  });

  describe('login', () => {
    it('returns mock token pair when useMockApi=true', async () => {
      const result = await login({ email: 'a@b.com', password: 'pw' });
      expect(result).toEqual(mockTokenPair);
      expect(postMock).not.toHaveBeenCalled();
    });

    it('calls POST /auth/login and maps snake_case to camelCase when useMockApi=false', async () => {
      mutableRuntime.useMockApi = false;
      postMock.mockResolvedValue({
        data: {
          access_token: 'real-access',
          refresh_token: 'real-refresh',
          token_type: 'bearer',
          expires_in: 900,
        },
      });

      const result = await login({ email: 'a@b.com', password: 'pw' });

      expect(postMock).toHaveBeenCalledWith('/auth/login', {
        email: 'a@b.com',
        password: 'pw',
      });
      expect(result).toEqual({
        accessToken: 'real-access',
        refreshToken: 'real-refresh',
        tokenType: 'bearer',
        expiresIn: 900,
      });
    });
  });

  describe('logout', () => {
    it('returns early when useMockApi=true', async () => {
      await logout('any');
      expect(postMock).not.toHaveBeenCalled();
    });

    it('posts the refresh token in snake_case body when useMockApi=false', async () => {
      mutableRuntime.useMockApi = false;
      postMock.mockResolvedValue({ data: undefined });

      await logout('refresh-xyz');

      expect(postMock).toHaveBeenCalledWith('/auth/logout', {
        refresh_token: 'refresh-xyz',
      });
    });
  });

  describe('getCurrentUser', () => {
    it('returns mock user when useMockApi=true', async () => {
      const result = await getCurrentUser();
      expect(result).toEqual(mockAuthenticatedUser);
      expect(getMock).not.toHaveBeenCalled();
    });

    it('calls GET /auth/me when useMockApi=false', async () => {
      mutableRuntime.useMockApi = false;
      getMock.mockResolvedValue({
        data: {
          id: 7,
          email: 'real@pcdf.test',
          name: 'Real User',
          role: 'INVESTIGATOR',
        },
      });

      const result = await getCurrentUser();

      expect(getMock).toHaveBeenCalledWith('/auth/me');
      expect(result).toEqual({
        id: 7,
        email: 'real@pcdf.test',
        name: 'Real User',
        role: 'INVESTIGATOR',
      });
    });
  });

  describe('adminResetPassword', () => {
    it('returns early when useMockApi=true', async () => {
      await adminResetPassword({
        targetUserId: 2,
        newPassword: 'np',
        adminPasswordConfirmation: 'ac',
      });
      expect(postMock).not.toHaveBeenCalled();
    });

    it('posts snake_case body when useMockApi=false', async () => {
      mutableRuntime.useMockApi = false;
      postMock.mockResolvedValue({ data: undefined });

      await adminResetPassword({
        targetUserId: 2,
        newPassword: 'np',
        adminPasswordConfirmation: 'ac',
      });

      expect(postMock).toHaveBeenCalledWith('/auth/admin/reset-password', {
        target_user_id: 2,
        new_password: 'np',
        admin_password_confirmation: 'ac',
      });
    });
  });
});
