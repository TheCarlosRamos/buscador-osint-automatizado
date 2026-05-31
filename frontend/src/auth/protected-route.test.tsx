import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

import { ProtectedRoute } from './protected-route';
import { SessionProvider } from './session-context';
import { SessionContext } from './session-context-internal';

function PrivateChild() {
  return <p>private content</p>;
}

function LoginStub() {
  return <p>login screen</p>;
}

describe('ProtectedRoute', () => {
  it('redirects unauthenticated users to /login', () => {
    render(
      <MemoryRouter initialEntries={['/secret']}>
        <SessionProvider>
          <Routes>
            <Route path="/login" element={<LoginStub />} />
            <Route
              path="/secret"
              element={
                <ProtectedRoute>
                  <PrivateChild />
                </ProtectedRoute>
              }
            />
          </Routes>
        </SessionProvider>
      </MemoryRouter>,
    );
    expect(screen.getByText('login screen')).toBeInTheDocument();
    expect(screen.queryByText('private content')).not.toBeInTheDocument();
  });

  it('renders children when authenticated', () => {
    // Bypass SessionProvider with a pre-authenticated context so the very
    // first render of ProtectedRoute sees isAuthenticated=true. Going
    // through SessionProvider's signIn() would race against ProtectedRoute's
    // initial redirect.
    const authedContext = {
      user: {
        id: 1,
        email: 'a@b.com',
        name: 'Tester',
        role: 'INVESTIGATOR' as const,
      },
      tokens: {
        accessToken: 'a',
        refreshToken: 'r',
        tokenType: 'bearer' as const,
        expiresIn: 900,
      },
      isAuthenticated: true,
      isRestoring: false,
      signIn: vi.fn(),
      signOut: vi.fn(),
    };

    render(
      <MemoryRouter initialEntries={['/secret']}>
        <SessionContext.Provider value={authedContext}>
          <Routes>
            <Route path="/login" element={<LoginStub />} />
            <Route
              path="/secret"
              element={
                <ProtectedRoute>
                  <PrivateChild />
                </ProtectedRoute>
              }
            />
          </Routes>
        </SessionContext.Provider>
      </MemoryRouter>,
    );

    expect(screen.getByText('private content')).toBeInTheDocument();
    expect(screen.queryByText('login screen')).not.toBeInTheDocument();
  });
});
