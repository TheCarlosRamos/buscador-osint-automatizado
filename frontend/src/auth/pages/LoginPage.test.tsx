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

import { ApiError } from '../../api/errors';
import { clearTokens } from '../../api/token-store';
import { SessionProvider } from '../session-context';
import { LoginPage } from './LoginPage';

function renderLogin() {
  return render(
    <MemoryRouter initialEntries={['/login']}>
      <SessionProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/" element={<p>dashboard placeholder</p>} />
        </Routes>
      </SessionProvider>
    </MemoryRouter>,
  );
}

describe('LoginPage', () => {
  beforeEach(() => {
    loginMock.mockReset();
    logoutMock.mockReset();
    getCurrentUserMock.mockReset();
    clearTokens();
  });

  it('submits credentials and navigates to / on success', async () => {
    loginMock.mockResolvedValue({
      accessToken: 'a',
      refreshToken: 'r',
      tokenType: 'bearer',
      expiresIn: 900,
    });
    getCurrentUserMock.mockResolvedValue({
      id: 1,
      email: 'admin@pcdf.example.com',
      name: 'Admin',
      role: 'ADMINISTRATOR',
    });

    renderLogin();

    await userEvent.type(screen.getByLabelText('E-mail'), 'admin@pcdf.example.com');
    await userEvent.type(screen.getByLabelText('Senha'), 'strong-pass');
    await userEvent.click(screen.getByRole('button', { name: 'Entrar' }));

    await waitFor(() => {
      expect(loginMock).toHaveBeenCalledWith({
        email: 'admin@pcdf.example.com',
        password: 'strong-pass',
      });
    });
    await waitFor(() => {
      expect(screen.getByText('dashboard placeholder')).toBeInTheDocument();
    });
  });

  it('blocks submit with empty fields and does not call the API (#329)', async () => {
    renderLogin();

    // Click Entrar without filling anything.
    await userEvent.click(screen.getByRole('button', { name: 'Entrar' }));

    expect(
      await screen.findByText(/Preencha o e-mail e a senha antes de prosseguir/i),
    ).toBeInTheDocument();
    expect(loginMock).not.toHaveBeenCalled();

    // Filling only the e-mail still blocks (password missing).
    await userEvent.type(screen.getByLabelText('E-mail'), 'a@b.com');
    await userEvent.click(screen.getByRole('button', { name: 'Entrar' }));
    expect(loginMock).not.toHaveBeenCalled();
  });

  it('shows the lockout message on 423 and stays on /login', async () => {
    loginMock.mockRejectedValue(
      new ApiError({
        message: 'Sessao expirada.',
        status: 423,
        code: 'HTTP_423',
        endpoint: '/auth/login',
        method: 'POST',
        retryable: false,
        details: { detail: 'account_locked' },
      }),
    );

    renderLogin();
    await userEvent.type(screen.getByLabelText('E-mail'), 'a@b.com');
    await userEvent.type(screen.getByLabelText('Senha'), 'x');
    await userEvent.click(screen.getByRole('button', { name: 'Entrar' }));

    expect(
      await screen.findByText(/Conta bloqueada após várias tentativas/i),
    ).toBeInTheDocument();
    expect(screen.queryByText('dashboard placeholder')).not.toBeInTheDocument();
  });

  it('maps the account_disabled code to a dedicated message (#374)', async () => {
    loginMock.mockRejectedValue(
      new ApiError({
        message: '403',
        status: 403,
        code: 'HTTP_403',
        endpoint: '/auth/login',
        method: 'POST',
        retryable: false,
        details: { detail: 'account_disabled' },
      }),
    );

    renderLogin();
    await userEvent.type(screen.getByLabelText('E-mail'), 'a@b.com');
    await userEvent.type(screen.getByLabelText('Senha'), 'x');
    await userEvent.click(screen.getByRole('button', { name: 'Entrar' }));

    expect(
      await screen.findByText(/Sua conta está desativada/i),
    ).toBeInTheDocument();
  });

  it('shows an offline message when the request never reached the server (#374)', async () => {
    loginMock.mockRejectedValue(
      new ApiError({
        message: 'Network Error',
        status: null,
        code: 'NETWORK_ERROR',
        endpoint: '/auth/login',
        method: 'POST',
        retryable: true,
        details: 'Network Error',
      }),
    );

    renderLogin();
    await userEvent.type(screen.getByLabelText('E-mail'), 'a@b.com');
    await userEvent.type(screen.getByLabelText('Senha'), 'x');
    await userEvent.click(screen.getByRole('button', { name: 'Entrar' }));

    expect(
      await screen.findByText(/Sem conexão com o servidor/i),
    ).toBeInTheDocument();
  });

  it('shows the invalid-credentials message on 401', async () => {
    loginMock.mockRejectedValue(
      new ApiError({
        message: 'Sessao expirada.',
        status: 401,
        code: 'HTTP_401',
        endpoint: '/auth/login',
        method: 'POST',
        retryable: false,
        details: null,
      }),
    );

    renderLogin();
    await userEvent.type(screen.getByLabelText('E-mail'), 'a@b.com');
    await userEvent.type(screen.getByLabelText('Senha'), 'wrong');
    await userEvent.click(screen.getByRole('button', { name: 'Entrar' }));

    expect(
      await screen.findByText(/Credenciais inválidas/i),
    ).toBeInTheDocument();
  });

  it('does not render raw JSON for unexpected errors', async () => {
    loginMock.mockRejectedValue(new Error('network down'));
    renderLogin();
    await userEvent.type(screen.getByLabelText('E-mail'), 'a@b.com');
    await userEvent.type(screen.getByLabelText('Senha'), 'x');
    await userEvent.click(screen.getByRole('button', { name: 'Entrar' }));

    expect(
      await screen.findByText(/Falha inesperada ao tentar autenticar/i),
    ).toBeInTheDocument();
  });
});
