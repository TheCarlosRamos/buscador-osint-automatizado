import type { TokenPair } from './types';

/**
 * Module-level mutable token bridge between React state and the Axios layer.
 *
 * The Axios interceptors (request + 401-refresh) need synchronous, non-React
 * access to the current tokens. The SessionContext keeps this object in sync
 * with its React state via useEffect, so reading from `tokenStore` always
 * returns the latest values without triggering React re-renders.
 *
 * Tokens are persisted in sessionStorage so a page refresh within the same
 * tab does not force re-authentication. sessionStorage is tab-scoped: closing
 * the tab or opening a new window starts a fresh session, bounding any XSS
 * exfiltration window to the active tab lifetime.
 */

const _SS_KEY = 'osint_session';

interface StoredSession {
  accessToken?: string;
  refreshToken?: string;
  tokenType?: 'bearer';
  expiresIn?: number;
}

function _loadFromStorage(): TokenStoreState {
  try {
    const raw = sessionStorage.getItem(_SS_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as StoredSession;
      return {
        accessToken: parsed.accessToken ?? null,
        refreshToken: parsed.refreshToken ?? null,
        tokenType: parsed.tokenType ?? null,
        expiresIn: parsed.expiresIn ?? null,
      };
    }
  } catch {
    // corrupt entry — ignore and start fresh
  }
  return { accessToken: null, refreshToken: null, tokenType: null, expiresIn: null };
}

export interface TokenStoreState {
  accessToken: string | null;
  refreshToken: string | null;
  tokenType: 'bearer' | null;
  expiresIn: number | null;
}

export const tokenStore: TokenStoreState = _loadFromStorage();

export function setTokens(pair: TokenPair): void {
  tokenStore.accessToken = pair.accessToken;
  tokenStore.refreshToken = pair.refreshToken;
  tokenStore.tokenType = pair.tokenType;
  tokenStore.expiresIn = pair.expiresIn;
  try {
    sessionStorage.setItem(_SS_KEY, JSON.stringify({
      accessToken: pair.accessToken,
      refreshToken: pair.refreshToken,
      tokenType: pair.tokenType,
      expiresIn: pair.expiresIn,
    }));
  } catch {
    // storage quota exceeded or private-browsing restriction — fall back to memory-only
  }
}

export function clearTokens(): void {
  tokenStore.accessToken = null;
  tokenStore.refreshToken = null;
  tokenStore.tokenType = null;
  tokenStore.expiresIn = null;
  try {
    sessionStorage.removeItem(_SS_KEY);
  } catch {
    // ignore
  }
}
