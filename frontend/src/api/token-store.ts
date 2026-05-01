import type { TokenPair } from './types';

/**
 * Module-level mutable token bridge between React state and the Axios layer.
 *
 * The Axios interceptors (request + 401-refresh) need synchronous, non-React
 * access to the current tokens. The SessionContext keeps this object in sync
 * with its React state via useEffect, so reading from `tokenStore` always
 * returns the latest values without triggering React re-renders.
 *
 * Tokens live ONLY in memory (no localStorage, no cookies) so an XSS exfil
 * is bounded to the lifetime of the running tab — page refresh resets them
 * and forces re-authentication, which matches issue #62's spec.
 */
export interface TokenStoreState {
  accessToken: string | null;
  refreshToken: string | null;
}

export const tokenStore: TokenStoreState = {
  accessToken: null,
  refreshToken: null,
};

export function setTokens(pair: TokenPair): void {
  tokenStore.accessToken = pair.accessToken;
  tokenStore.refreshToken = pair.refreshToken;
}

export function clearTokens(): void {
  tokenStore.accessToken = null;
  tokenStore.refreshToken = null;
}
