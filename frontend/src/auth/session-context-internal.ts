import { createContext } from 'react';

import type { AuthenticatedUser, TokenPair } from '../api/types';

export interface SessionState {
  user: AuthenticatedUser | null;
  tokens: TokenPair | null;
}

export interface SessionContextValue extends SessionState {
  isAuthenticated: boolean;
  isRestoring: boolean;
  signIn(tokens: TokenPair): Promise<void>;
  signOut(): Promise<void>;
}

export const SessionContext = createContext<SessionContextValue | null>(null);
