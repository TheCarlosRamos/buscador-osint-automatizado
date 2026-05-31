import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

import type { UserRole } from '../api/types';
import { SessionContext } from '../auth/session-context-internal';
import { Sidebar } from './Sidebar';

function renderAs(role: UserRole) {
  return render(
    <MemoryRouter>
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
        <Sidebar />
      </SessionContext.Provider>
    </MemoryRouter>,
  );
}

describe('Sidebar', () => {
  it('shows shared links to INVESTIGATOR and hides privileged ones', () => {
    renderAs('INVESTIGATOR');
    expect(screen.getByRole('link', { name: 'Nova Busca' })).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: 'Minhas Buscas' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Dossiês' })).toBeInTheDocument();
    expect(
      screen.queryByRole('link', { name: 'Audit Log' }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('link', { name: 'Gerenciar Usuários' }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('link', { name: 'Saúde dos Scrapers' }),
    ).not.toBeInTheDocument();
  });

  it('shows Audit Log to SUPERVISOR but hides admin-only links', () => {
    renderAs('SUPERVISOR');
    expect(
      screen.getByRole('link', { name: 'Audit Log' }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('link', { name: 'Gerenciar Usuários' }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('link', { name: 'Saúde dos Scrapers' }),
    ).not.toBeInTheDocument();
  });

  it('shows every link to ADMINISTRATOR', () => {
    renderAs('ADMINISTRATOR');
    for (const label of [
      'Nova Busca',
      'Minhas Buscas',
      'Dossiês',
      'Audit Log',
      'Gerenciar Usuários',
      'Saúde dos Scrapers',
    ]) {
      expect(screen.getByRole('link', { name: label })).toBeInTheDocument();
    }
  });
});
