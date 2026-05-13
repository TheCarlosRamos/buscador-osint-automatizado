import { Card } from '../../design-system/components';
import { useSession } from '../use-session';
import './auth-pages.css';

export function DashboardPage() {
  const { user } = useSession();

  return (
    <main className="dashboard-shell">
      <header className="dashboard-header">
        <p className="dashboard-header__eyebrow">Difraudes · CORF / PCDF</p>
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
      </Card>
    </main>
  );
}
