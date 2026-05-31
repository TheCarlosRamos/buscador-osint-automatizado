import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

vi.mock('../api/runtime', () => ({
  apiRuntime: {
    inactivityTimeoutMs: 500,
  },
}));

import { SessionContext } from './session-context-internal';
import type { SessionContextValue } from './session-context-internal';
import { useInactivityTimeout } from './use-inactivity-timeout';

function ProtectedShell() {
  useInactivityTimeout();
  return <p>protected</p>;
}

function makeAuthedContext(
  signOut: () => Promise<void>,
): SessionContextValue {
  return {
    user: {
      id: 1,
      email: 'a@b.com',
      name: 'Tester',
      role: 'INVESTIGATOR',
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
    signOut,
  };
}

function renderProtected(signOut: () => Promise<void>) {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <SessionContext.Provider value={makeAuthedContext(signOut)}>
        <Routes>
          <Route path="/" element={<ProtectedShell />} />
          <Route path="/login" element={<p>login screen</p>} />
        </Routes>
      </SessionContext.Provider>
    </MemoryRouter>,
  );
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

describe('useInactivityTimeout', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it(
    'redirects to /login after the inactivity threshold',
    async () => {
      const signOut = vi.fn().mockResolvedValue(undefined);
      renderProtected(signOut);
      expect(screen.getByText('protected')).toBeInTheDocument();

      expect(
        await screen.findByText('login screen', {}, { timeout: 2000 }),
      ).toBeInTheDocument();
      expect(signOut).toHaveBeenCalledTimes(1);
    },
    { timeout: 5000 },
  );

  it(
    'resets the timer on user activity',
    async () => {
      const signOut = vi.fn().mockResolvedValue(undefined);
      renderProtected(signOut);
      expect(screen.getByText('protected')).toBeInTheDocument();

      // Halfway to the 500ms threshold, simulate activity → resets the timer.
      await sleep(300);
      window.dispatchEvent(new Event('mousemove'));

      // 200ms more — total 500ms elapsed, but only 200ms since reset.
      await sleep(200);
      expect(signOut).not.toHaveBeenCalled();
      expect(screen.getByText('protected')).toBeInTheDocument();

      // Wait long enough for the (post-reset) timer to fire.
      expect(
        await screen.findByText('login screen', {}, { timeout: 1500 }),
      ).toBeInTheDocument();
      expect(signOut).toHaveBeenCalledTimes(1);
    },
    { timeout: 5000 },
  );
});
