import { describe, expect, it, vi, beforeEach } from 'vitest';
import { act } from 'react';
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

import { SessionProvider } from '../session-context';
import { useSession } from '../use-session';
import type { TokenPair } from '../../api/types';
import { DashboardPage } from './DashboardPage';

const tokens: TokenPair = {
  accessToken: 'a',
  refreshToken: 'r',
  tokenType: 'bearer',
  expiresIn: 900,
};

function Primer({ children }: { children: React.ReactNode }) {
  const { signIn, isAuthenticated } = useSession();
  if (!isAuthenticated) {
    return (
      <button
        onClick={() => {
          void signIn(tokens);
        }}
      >
        prime
      </button>
    );
  }
  return <>{children}</>;
}

async function renderDashboardSignedIn() {
  getCurrentUserMock.mockResolvedValue({
    id: 1,
    email: 'admin@pcdf.example.com',
    name: 'Admin Mock',
    role: 'ADMINISTRATOR',
  });

  render(
    <MemoryRouter initialEntries={['/']}>
      <SessionProvider>
        <Primer>
          <Routes>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/login" element={<p>login screen</p>} />
          </Routes>
        </Primer>
      </SessionProvider>
    </MemoryRouter>,
  );

  await act(async () => {
    screen.getByRole('button', { name: 'prime' }).click();
    await Promise.resolve();
  });
}

describe('DashboardPage', () => {
  beforeEach(() => {
    vi.useRealTimers();
    loginMock.mockReset();
    logoutMock.mockReset();
    getCurrentUserMock.mockReset();
  });

  it('renders the user identity card', async () => {
    await renderDashboardSignedIn();
    await waitFor(() => {
      expect(screen.getByText('Admin Mock')).toBeInTheDocument();
    });
    expect(screen.getByText('admin@pcdf.example.com')).toBeInTheDocument();
    expect(screen.getByText('ADMINISTRATOR')).toBeInTheDocument();
  });

  it('logout button calls logout and navigates to /login', async () => {
    logoutMock.mockResolvedValue(undefined);
    await renderDashboardSignedIn();
    await waitFor(() => {
      expect(screen.getByText('Admin Mock')).toBeInTheDocument();
    });

    await userEvent.click(screen.getByRole('button', { name: 'Sair' }));

    await waitFor(() => {
      expect(logoutMock).toHaveBeenCalledWith('r');
    });
    await waitFor(() => {
      expect(screen.getByText('login screen')).toBeInTheDocument();
    });
  });
});
