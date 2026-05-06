import { useState } from 'react';
import { Outlet, useNavigate } from 'react-router-dom';

import { Button } from '../design-system/components';
import { useInactivityTimeout } from '../auth/use-inactivity-timeout';
import { useSession } from '../auth/use-session';
import { Sidebar } from './Sidebar';
import './layout.css';

export function AppLayout() {
  useInactivityTimeout();
  const navigate = useNavigate();
  const { signOut } = useSession();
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
    <div className="app-shell">
      <Sidebar />
      <div className="app-shell__main">
        <header className="app-shell__topbar">
          <Button
            variant="ghost"
            size="sm"
            onClick={handleLogout}
            loading={signingOut}
          >
            Sair
          </Button>
        </header>
        <main className="app-shell__content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
