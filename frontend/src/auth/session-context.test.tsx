import { act } from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, renderHook, screen } from '@testing-library/react';

const { getCurrentUserMock, logoutMock } = vi.hoisted(() => ({
  getCurrentUserMock: vi.fn(),
  logoutMock: vi.fn(),
}));

vi.mock('../api/auth', () => ({
  getCurrentUser: getCurrentUserMock,
  logout: logoutMock,
}));

import { tokenStore } from '../api/token-store';
import type { TokenPair } from '../api/types';
import { SessionProvider } from './session-context';
import { useSession } from './use-session';

const tokens: TokenPair = {
  accessToken: 'access-1',
  refreshToken: 'refresh-1',
  tokenType: 'bearer',
  expiresIn: 900,
};

const adminUser = {
  id: 1,
  email: 'admin@pcdf.example.com',
  name: 'Admin',
  role: 'ADMINISTRATOR' as const,
};

describe('SessionContext', () => {
  beforeEach(() => {
    getCurrentUserMock.mockReset();
    logoutMock.mockReset();
    tokenStore.accessToken = null;
    tokenStore.refreshToken = null;
  });

  it('throws when useSession is used outside SessionProvider', () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    expect(() => renderHook(() => useSession())).toThrow(
      /must be used within a <SessionProvider>/,
    );
    consoleError.mockRestore();
  });

  it('signIn populates user from getCurrentUser and updates tokenStore', async () => {
    getCurrentUserMock.mockResolvedValue(adminUser);

    const { result } = renderHook(() => useSession(), {
      wrapper: ({ children }) => <SessionProvider>{children}</SessionProvider>,
    });

    expect(result.current.isAuthenticated).toBe(false);
    await act(async () => {
      await result.current.signIn(tokens);
    });

    expect(getCurrentUserMock).toHaveBeenCalledTimes(1);
    expect(result.current.user).toEqual(adminUser);
    expect(result.current.tokens).toEqual(tokens);
    expect(result.current.isAuthenticated).toBe(true);
    expect(tokenStore.accessToken).toBe('access-1');
    expect(tokenStore.refreshToken).toBe('refresh-1');
  });

  it('signOut calls logout with refresh token, clears state and tokenStore', async () => {
    getCurrentUserMock.mockResolvedValue(adminUser);
    logoutMock.mockResolvedValue(undefined);

    const { result } = renderHook(() => useSession(), {
      wrapper: ({ children }) => <SessionProvider>{children}</SessionProvider>,
    });

    await act(async () => {
      await result.current.signIn(tokens);
    });
    await act(async () => {
      await result.current.signOut();
    });

    expect(logoutMock).toHaveBeenCalledWith('refresh-1');
    expect(result.current.user).toBeNull();
    expect(result.current.tokens).toBeNull();
    expect(result.current.isAuthenticated).toBe(false);
    expect(tokenStore.accessToken).toBeNull();
    expect(tokenStore.refreshToken).toBeNull();
  });

  it('signOut still clears local state when backend rejects logout', async () => {
    getCurrentUserMock.mockResolvedValue(adminUser);
    logoutMock.mockRejectedValue(new Error('boom'));

    const { result } = renderHook(() => useSession(), {
      wrapper: ({ children }) => <SessionProvider>{children}</SessionProvider>,
    });

    await act(async () => {
      await result.current.signIn(tokens);
    });
    await act(async () => {
      await result.current.signOut();
    });

    expect(result.current.isAuthenticated).toBe(false);
    expect(tokenStore.accessToken).toBeNull();
  });

  it('exposes the same context to children components', () => {
    function Probe() {
      const { isAuthenticated } = useSession();
      return <span>{isAuthenticated ? 'in' : 'out'}</span>;
    }
    render(
      <SessionProvider>
        <Probe />
      </SessionProvider>,
    );
    expect(screen.getByText('out')).toBeInTheDocument();
  });
});
