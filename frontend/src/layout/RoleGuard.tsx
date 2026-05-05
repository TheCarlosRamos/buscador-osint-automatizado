import type { ReactNode } from 'react';
import { Navigate } from 'react-router-dom';

import { useSession } from '../auth/use-session';
import type { UserRole } from '../api/types';

export interface RoleGuardProps {
  allowed: ReadonlyArray<UserRole>;
  children: ReactNode;
}

export function RoleGuard({ allowed, children }: RoleGuardProps) {
  const { user } = useSession();
  if (!user || !allowed.includes(user.role)) {
    return <Navigate to="/" replace />;
  }
  return <>{children}</>;
}
