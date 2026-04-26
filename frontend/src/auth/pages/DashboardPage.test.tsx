import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const { loginMock, logoutMock, getCurrentUserMock } = vi.hoisted(() => ({
  loginMock: vi.fn(),
  logoutMock: vi.fn(),
  getCurrentUserMock: vi.fn(),
}));

vi.mock('../../api/auth', () => ({
  login: loginMock,
  logout: logoutMock,
  getCurrentUser: getCurrentUserMock,
}));

import { SessionContext } from '../session-context-internal';
import type { SessionContextValue } from '../session-context-internal';
import { DashboardPage } from './DashboardPage';

const authedUser = {
  id: 1,
  email: 'admin@pcdf.example.com',
  name: 'Admin Mock',
  role: 'ADMINISTRATOR' as const,
};

function makeAuthedContext(
  overrides: Partial<SessionContextValue> = {},
): SessionContextValue {
  return {
    user: authedUser,
    tokens: {
      accessToken: 'a',
      refreshToken: 'r',
      tokenType: 'bearer',
      expiresIn: 900,
    },
    isAuthenticated: true,
    signIn: vi.fn(),
    signOut: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
}

function renderDashboardWithContext(ctx: SessionContextValue) {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <SessionContext.Provider value={ctx}>
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/login" element={<p>login screen</p>} />
        </Routes>
      </SessionContext.Provider>
    </MemoryRouter>,
  );
}

describe('DashboardPage', () => {
  beforeEach(() => {
    loginMock.mockReset();
    logoutMock.mockReset();
    getCurrentUserMock.mockReset();
  });

  it('renders the user identity card', () => {
    renderDashboardWithContext(makeAuthedContext());
    expect(screen.getByText('Admin Mock')).toBeInTheDocument();
    expect(screen.getByText('admin@pcdf.example.com')).toBeInTheDocument();
    expect(screen.getByText('ADMINISTRATOR')).toBeInTheDocument();
  });

  it('logout button calls signOut and navigates to /login', async () => {
    const signOut = vi.fn().mockResolvedValue(undefined);
    renderDashboardWithContext(makeAuthedContext({ signOut }));

    await userEvent.click(screen.getByRole('button', { name: 'Sair' }));

    await waitFor(() => {
      expect(signOut).toHaveBeenCalledTimes(1);
    });
    expect(await screen.findByText('login screen')).toBeInTheDocument();
  });
});
