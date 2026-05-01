import { useContext } from 'react';

import { SessionContext } from './session-context-internal';
import type { SessionContextValue } from './session-context-internal';

export function useSession(): SessionContextValue {
  const ctx = useContext(SessionContext);
  if (!ctx) {
    throw new Error('useSession must be used within a <SessionProvider>');
  }
  return ctx;
}
