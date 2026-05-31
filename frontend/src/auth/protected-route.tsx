import type { ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';

import { useSession } from './use-session';

export interface ProtectedRouteProps {
  children: ReactNode;
}

export function ProtectedRoute({ children }: ProtectedRouteProps) {
  const { isAuthenticated, isRestoring } = useSession();
  const location = useLocation();
  if (isRestoring) return null;
  if (!isAuthenticated) {
    // Preserve the attempted URL (pathname + search) so the login page can
    // return the user there after a successful sign-in. Without this, deep
    // links into protected routes always land on ``/`` after auth, which
    // surprises users and forces extra clicks.
    return (
      <Navigate
        to="/login"
        replace
        state={{
          from: { pathname: location.pathname, search: location.search },
        }}
      />
    );
  }
  return <>{children}</>;
}
