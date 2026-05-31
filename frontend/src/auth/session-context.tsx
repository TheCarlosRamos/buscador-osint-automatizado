import { useCallback, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';

import { getCurrentUser, logout as logoutRequest } from '../api/auth';
import { clearTokens, setTokens, tokenStore } from '../api/token-store';
import type { TokenPair } from '../api/types';
import {
  SessionContext,
  type SessionContextValue,
  type SessionState,
} from './session-context-internal';

export function SessionProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<SessionState>({
    user: null,
    tokens: null,
  });
  const [isRestoring, setIsRestoring] = useState(() => !!tokenStore.accessToken);

  useEffect(() => {
    const { accessToken, refreshToken, tokenType, expiresIn } = tokenStore;
    if (!accessToken || !refreshToken) return;
    getCurrentUser()
      .then(user => setState({
        tokens: { accessToken, refreshToken, tokenType: tokenType ?? 'bearer', expiresIn: expiresIn ?? 0 },
        user,
      }))
      .catch(() => clearTokens())
      .finally(() => setIsRestoring(false));
  }, []); // runs once on mount to restore session from sessionStorage

  const signIn = useCallback(async (tokens: TokenPair) => {
    setTokens(tokens);
    const user = await getCurrentUser();
    setState({ tokens, user });
  }, []);

  const signOut = useCallback(async () => {
    const refresh = state.tokens?.refreshToken;
    if (refresh) {
      try {
        await logoutRequest(refresh);
      } catch {
        // Backend rejection should not strand the UI — clearing local state
        // and tokens is the safer default; the audit row still records the
        // attempt server-side if the request reached it.
      }
    }
    clearTokens();
    setState({ tokens: null, user: null });
  }, [state.tokens?.refreshToken]);

  const value = useMemo<SessionContextValue>(
    () => ({
      ...state,
      isAuthenticated: state.tokens !== null && state.user !== null,
      isRestoring,
      signIn,
      signOut,
    }),
    [state, isRestoring, signIn, signOut],
  );

  return (
    <SessionContext.Provider value={value}>{children}</SessionContext.Provider>
  );
}
