import { act } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const { getCurrentUserMock, logoutMock } = vi.hoisted(() => ({
  getCurrentUserMock: vi.fn(),
  logoutMock: vi.fn(),
}));

vi.mock('../api/auth', () => ({
  getCurrentUser: getCurrentUserMock,
  logout: logoutMock,
}));

import { ProtectedRoute } from './protected-route';
import { SessionProvider } from './session-context';
import { useSession } from './use-session';

function PrivateChild() {
  return <p>private content</p>;
}

function LoginStub() {
  return <p>login screen</p>;
}

function PrimerOnMount({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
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

  it('renders children when authenticated', async () => {
    getCurrentUserMock.mockResolvedValue({
      id: 1,
      email: 'a@b.com',
      name: 'Tester',
      role: 'INVESTIGATOR',
    });

    function SignInTrigger() {
      const { signIn } = useSession();
      return (
        <button
          onClick={() =>
            signIn({
              accessToken: 'a',
              refreshToken: 'r',
              tokenType: 'bearer',
              expiresIn: 900,
            })
          }
        >
          sign in
        </button>
      );
    }

    render(
      <MemoryRouter initialEntries={['/secret']}>
        <SessionProvider>
          <PrimerOnMount>
            <SignInTrigger />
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
          </PrimerOnMount>
        </SessionProvider>
      </MemoryRouter>,
    );

    expect(screen.queryByText('private content')).not.toBeInTheDocument();
    await act(async () => {
      screen.getByRole('button', { name: 'sign in' }).click();
      // flush the awaited getCurrentUser microtask
      await Promise.resolve();
    });

    expect(screen.getByText('private content')).toBeInTheDocument();
  });
});
