import { useState, type FormEvent } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

import { login } from '../../api/auth';
import { ApiError } from '../../api/errors';
import {
  Alert,
  Button,
  Card,
  FormField,
  Input,
} from '../../design-system/components';
import { useSession } from '../use-session';
import brasaoPCDF from '../../design-system/assets/20-brasao_PCDF.png';
import { PasswordToggleIcon } from '../../design-system/components/PasswordToggleIcon';
import './auth-pages.css';

function mapLoginError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 423) {
      return 'Conta bloqueada após 5 tentativas. Aguarde 15 minutos e tente novamente.';
    }
    if (error.status === 401) {
      return 'Credenciais inválidas. Verifique seu e-mail e senha.';
    }
    return error.message;
  }
  return 'Falha inesperada ao tentar autenticar. Tente novamente.';
}

interface RedirectFromState {
  from?: { pathname: string; search?: string };
}

function readRedirectTarget(state: unknown): string {
  if (state && typeof state === 'object' && 'from' in state) {
    const from = (state as RedirectFromState).from;
    if (from && typeof from.pathname === 'string') {
      const search = typeof from.search === 'string' ? from.search : '';
      return `${from.pathname}${search}`;
    }
  }
  return '/';
}

export function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { signIn } = useSession();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);
    // Guard empty fields before hitting the API (#329): the form uses
    // ``noValidate`` so the browser won't catch blanks, and an empty
    // payload would come back as a confusing 401 "Credenciais inválidas"
    // while also inflating the audit trail with a denied-access record.
    if (!email.trim() || !password.trim()) {
      setErrorMessage('Preencha o e-mail e a senha antes de prosseguir.');
      return;
    }
    setSubmitting(true);
    try {
      const tokens = await login({ email, password });
      await signIn(tokens);
      // After sign-in, return the user to the URL they originally tried
      // to reach (set by ``ProtectedRoute``); fall back to the dashboard.
      navigate(readRedirectTarget(location.state), { replace: true });
    } catch (err) {
      setErrorMessage(mapLoginError(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="auth-shell">
      <Card elevated className="auth-card">
        <div className="auth-card__brand">
          <img src={brasaoPCDF} alt="Brasão PCDF" className="auth-card__logo" />
          <p className="auth-card__eyebrow">CORF / PCDF</p>
          <h1 className="auth-card__title">Difraudes</h1>
          <p className="auth-card__subtitle">
            Acesse com suas credenciais institucionais.
          </p>
        </div>

        {errorMessage ? (
          <Alert tone="error" title="Não foi possível entrar">
            {errorMessage}
          </Alert>
        ) : null}

        <form className="auth-form" onSubmit={handleSubmit} noValidate>
          <FormField label="E-mail" htmlFor="login-email">
            <Input
              id="login-email"
              name="email"
              type="email"
              autoComplete="email"
              value={email}
              required
              onChange={(e) => setEmail(e.target.value)}
              disabled={submitting}
            />
          </FormField>

          <FormField label="Senha" htmlFor="login-password">
            <div className="auth-password-field">
              <Input
                id="login-password"
                name="password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="current-password"
                value={password}
                required
                minLength={1}
                onChange={(e) => setPassword(e.target.value)}
                disabled={submitting}
              />
              <button
                type="button"
                className="auth-password-toggle"
                onClick={() => setShowPassword((v) => !v)}
                aria-label={showPassword ? 'Ocultar senha' : 'Mostrar senha'}
                tabIndex={-1}
              >
                <PasswordToggleIcon visible={showPassword} />
              </button>
            </div>
          </FormField>

          <div className="auth-form__actions">
            <Button
              type="submit"
              variant="primary"
              size="lg"
              loading={submitting}
            >
              {submitting ? 'Entrando…' : 'Entrar'}
            </Button>
          </div>
        </form>
      </Card>
    </main>
  );
}
