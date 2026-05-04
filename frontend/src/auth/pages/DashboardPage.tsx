import { useState } from 'react';
import { useNavigate } from 'react-router-dom';

import { Button, Card } from '../../design-system/components';
import { useSession } from '../use-session';
import { useInactivityTimeout } from '../use-inactivity-timeout';
import './auth-pages.css';

export function DashboardPage() {
  useInactivityTimeout();
  const navigate = useNavigate();
  const { user, signOut } = useSession();
  const [signingOut, setSigningOut] = useState(false);

  async function handleLogout() {
    setSigningOut(true);
    try {
      await signOut();
    } finally {
      navigate('/login', { replace: true });
    }
  }

  return (
    <main className="dashboard-shell">
      <header className="dashboard-header">
        <p className="dashboard-header__eyebrow">PCDF · OSINT</p>
        <h1 className="dashboard-header__title">Painel inicial</h1>
      </header>

      <Card>
        <div className="dashboard-card__row">
          <div className="dashboard-card__field">
            <span className="dashboard-card__label">Nome</span>
            <span className="dashboard-card__value">{user?.name ?? '—'}</span>
          </div>
          <div className="dashboard-card__field">
            <span className="dashboard-card__label">E-mail</span>
            <span className="dashboard-card__value">{user?.email ?? '—'}</span>
          </div>
          <div className="dashboard-card__field">
            <span className="dashboard-card__label">Perfil</span>
            <span className="dashboard-card__value">{user?.role ?? '—'}</span>
          </div>
        </div>

        <div className="dashboard-card__actions">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => navigate('/dossiers')}
          >
            Dossiês gerados
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={handleLogout}
            loading={signingOut}
          >
            Sair
          </Button>
        </div>
      </Card>
    </main>
  );
}
