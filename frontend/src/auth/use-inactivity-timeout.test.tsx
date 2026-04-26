import { act } from 'react';
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { render, screen } from '@testing-library/react';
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

vi.mock('../api/runtime', () => ({
  apiRuntime: {
    inactivityTimeoutMs: 1000,
  },
}));

import { SessionProvider } from './session-context';
import { useSession } from './use-session';
import { useInactivityTimeout } from './use-inactivity-timeout';
import type { TokenPair } from '../api/types';

function ProtectedShell() {
  useInactivityTimeout();
  return <p>protected</p>;
}

function Primer() {
  const { signIn, isAuthenticated } = useSession();
  if (!isAuthenticated) {
    return (
      <button
        onClick={() => {
          void signIn({
            accessToken: 'a',
            refreshToken: 'r',
            tokenType: 'bearer',
            expiresIn: 900,
          } satisfies TokenPair);
        }}
      >
        prime
      </button>
    );
  }
  return (
    <Routes>
      <Route path="/" element={<ProtectedShell />} />
      <Route path="/login" element={<p>login screen</p>} />
    </Routes>
  );
}

async function bootSignedIn() {
  getCurrentUserMock.mockResolvedValue({
    id: 1,
    email: 'a@b.com',
    name: 'Tester',
    role: 'INVESTIGATOR',
  });
  logoutMock.mockResolvedValue(undefined);

  render(
    <MemoryRouter initialEntries={['/']}>
      <SessionProvider>
        <Primer />
      </SessionProvider>
    </MemoryRouter>,
  );

  await act(async () => {
    screen.getByRole('button', { name: 'prime' }).click();
    await Promise.resolve();
  });
}

describe('useInactivityTimeout', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    loginMock.mockReset();
    logoutMock.mockReset();
    getCurrentUserMock.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('redirects to /login after the inactivity threshold', async () => {
    await bootSignedIn();
    expect(screen.getByText('protected')).toBeInTheDocument();

    await act(async () => {
      vi.advanceTimersByTime(1000);
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(logoutMock).toHaveBeenCalledTimes(1);
    expect(screen.getByText('login screen')).toBeInTheDocument();
  });

  it('resets the timer on user activity', async () => {
    await bootSignedIn();
    expect(screen.getByText('protected')).toBeInTheDocument();

    // 600ms in, simulate activity — should reset the 1000ms timer.
    await act(async () => {
      vi.advanceTimersByTime(600);
      window.dispatchEvent(new Event('mousemove'));
    });

    // 600ms more (total 1200ms but 600ms since last activity) — still active.
    await act(async () => {
      vi.advanceTimersByTime(600);
      await Promise.resolve();
    });
    expect(logoutMock).not.toHaveBeenCalled();
    expect(screen.getByText('protected')).toBeInTheDocument();

    // After another 500ms (total 1100ms since reset) — fires.
    await act(async () => {
      vi.advanceTimersByTime(500);
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(logoutMock).toHaveBeenCalledTimes(1);
  });
});
