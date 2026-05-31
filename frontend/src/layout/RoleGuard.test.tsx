import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

import type { UserRole } from '../api/types';
import { SessionContext } from '../auth/session-context-internal';
import { RoleGuard } from './RoleGuard';

function HomeStub() {
  return <p>home page</p>;
}

function AdminStub() {
  return <p>admin page</p>;
}

function renderAt(role: UserRole, path: string, allowed: UserRole[]) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <SessionContext.Provider
        value={{
          user: { id: 1, email: 'a@b.com', name: 'Tester', role },
          tokens: {
            accessToken: 'a',
            refreshToken: 'r',
            tokenType: 'bearer',
            expiresIn: 900,
          },
          isAuthenticated: true,
          isRestoring: false,
          signIn: vi.fn(),
          signOut: vi.fn(),
        }}
      >
        <Routes>
          <Route path="/" element={<HomeStub />} />
          <Route
            path="/admin"
            element={
              <RoleGuard allowed={allowed}>
                <AdminStub />
              </RoleGuard>
            }
          />
        </Routes>
      </SessionContext.Provider>
    </MemoryRouter>,
  );
}

describe('RoleGuard', () => {
  it('redirects to / when role is not allowed', () => {
    renderAt('INVESTIGATOR', '/admin', ['ADMINISTRATOR']);
    expect(screen.getByText('home page')).toBeInTheDocument();
    expect(screen.queryByText('admin page')).not.toBeInTheDocument();
  });

  it('renders children when role is allowed', () => {
    renderAt('ADMINISTRATOR', '/admin', ['ADMINISTRATOR']);
    expect(screen.getByText('admin page')).toBeInTheDocument();
    expect(screen.queryByText('home page')).not.toBeInTheDocument();
  });

  it('redirects SUPERVISOR away from ADMINISTRATOR-only routes', () => {
    renderAt('SUPERVISOR', '/admin', ['ADMINISTRATOR']);
    expect(screen.getByText('home page')).toBeInTheDocument();
  });

  it('admits SUPERVISOR to a SUPERVISOR-or-ADMIN route', () => {
    renderAt('SUPERVISOR', '/admin', ['SUPERVISOR', 'ADMINISTRATOR']);
    expect(screen.getByText('admin page')).toBeInTheDocument();
  });
});
