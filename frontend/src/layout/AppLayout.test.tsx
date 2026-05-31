import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const { loginMock, logoutMock, getCurrentUserMock } = vi.hoisted(() => ({
  loginMock: vi.fn(),
  logoutMock: vi.fn(),
  getCurrentUserMock: vi.fn(),
}));

vi.mock('../api/auth', () => ({
  login: loginMock,
  logout: logoutMock,
  getCurrentUser: getCurrentUserMock,
}));

import { SessionContext } from '../auth/session-context-internal';
import type { SessionContextValue } from '../auth/session-context-internal';
import { AppLayout } from './AppLayout';

function makeAuthedContext(
  overrides: Partial<SessionContextValue> = {},
): SessionContextValue {
  return {
    user: {
      id: 1,
      email: 'admin@pcdf.example.com',
      name: 'Admin Mock',
      role: 'ADMINISTRATOR' as const,
    },
    tokens: {
      accessToken: 'a',
      refreshToken: 'r',
      tokenType: 'bearer',
      expiresIn: 900,
    },
    isAuthenticated: true,
    isRestoring: false,
    signIn: vi.fn(),
    signOut: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
}

describe('AppLayout', () => {
  beforeEach(() => {
    logoutMock.mockReset();
    getCurrentUserMock.mockReset();
  });

  it('logout button in topbar calls signOut and navigates to /login', async () => {
    const signOut = vi.fn().mockResolvedValue(undefined);
    render(
      <MemoryRouter initialEntries={['/']}>
        <SessionContext.Provider value={makeAuthedContext({ signOut })}>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="/" element={<p>home content</p>} />
            </Route>
            <Route path="/login" element={<p>login screen</p>} />
          </Routes>
        </SessionContext.Provider>
      </MemoryRouter>,
    );

    await userEvent.click(screen.getByRole('button', { name: 'Sair' }));

    await waitFor(() => {
      expect(signOut).toHaveBeenCalledTimes(1);
    });
    expect(await screen.findByText('login screen')).toBeInTheDocument();
  });
});
