import { EventSourcePolyfill } from 'event-source-polyfill';
import { useEffect, useRef, useState } from 'react';

import { apiRuntime } from '../api/runtime';
import { subscribeMock } from '../api/mock-search-events';
import { tokenStore } from '../api/token-store';
import type { SearchEvent, SearchEventType } from '../api/types';

/**
 * SSE consumer for issues #14 / #63 / #64.
 *
 * The standard browser ``EventSource`` API does not let us attach a
 * ``Authorization`` header — and the backend SSE endpoint is JWT-Bearer
 * gated (``backend/src/auth/dependencies.get_current_user``). We use
 * ``event-source-polyfill`` to keep the same lifecycle semantics while
 * passing the access token in a header. Reads the token live from
 * :mod:`api/token-store` so a refresh-rotate (the axios 401 interceptor)
 * is picked up the next time the hook re-opens.
 *
 * Status state machine:
 *
 *   idle → connecting → open → (error → closed)
 *                            ↘ closed (component unmounted)
 *
 * The page consumes ``status`` to decide when to start the polling
 * fallback (5s on ``/api/searches/{id}/status`` per the issue ACs).
 *
 * Under ``VITE_USE_MOCK_API=true`` the hook short-circuits to the
 * in-memory dispatcher exposed by :mod:`api/mock-search-events` so the
 * progress page works without a backend (Playwright + dev preview).
 */

export type EventStreamStatus =
  | 'idle'
  | 'connecting'
  | 'open'
  | 'error'
  | 'closed';

export interface UseEventStreamOptions {
  /** Full SSE URL. ``null`` keeps the hook idle (e.g. before search id is known). */
  url: string | null;
  /** Search id — required in mock mode so the in-memory dispatcher knows which lifecycle to subscribe to. */
  searchId: number | null;
  /** Subset of backend ``EventType`` values to subscribe to. Defaults to all known event types. */
  eventTypes?: SearchEventType[];
  /** Disable to pause / unmount-equivalent without changing the URL. */
  enabled?: boolean;
  /** Called for each parsed event. */
  onEvent: (event: SearchEvent, type: SearchEventType) => void;
}

export interface UseEventStreamResult {
  status: EventStreamStatus;
  lastError: Error | null;
}

const DEFAULT_EVENT_TYPES: SearchEventType[] = [
  'SEARCH_STARTED',
  'SEARCH_COMPLETED',
  'SEARCH_FAILED',
  'SCRAPER_STARTED',
  'SCRAPER_COMPLETED',
  'SCRAPER_FAILED',
  'ETL_STARTED',
  'ETL_COMPLETED',
  'ETL_FAILED',
  'DOSSIER_GENERATION_STARTED',
  'DOSSIER_GENERATION_PROGRESS',
  'DOSSIER_GENERATION_COMPLETED',
  'DOSSIER_GENERATION_FAILED',
];

interface BackendSearchEvent {
  event_type: SearchEventType;
  search_id: number;
  dossier_id?: number | null;
  timestamp: string;
  user_id?: number;
  details?: Record<string, unknown>;
}

function mapBackendEvent(raw: BackendSearchEvent): SearchEvent {
  return {
    eventType: raw.event_type,
    searchId: raw.search_id,
    dossierId: raw.dossier_id ?? null,
    timestamp: raw.timestamp,
    userId: raw.user_id,
    details: raw.details ?? {},
  };
}

export function useEventStream(
  options: UseEventStreamOptions,
): UseEventStreamResult {
  const { url, searchId, eventTypes, enabled = true, onEvent } = options;
  const [status, setStatus] = useState<EventStreamStatus>('idle');
  const [lastError, setLastError] = useState<Error | null>(null);
  // Bumping this re-runs the connect effect, which re-reads the access
  // token from ``tokenStore`` (#331). The axios 401 interceptor rotates
  // the token roughly every 15 min; the polyfill reconnects with the
  // headers it was opened with, so a rotated token would otherwise make
  // the reopened stream 401 silently. On ``error`` we schedule a reconnect
  // so the next attempt picks up the current token.
  const [reconnectNonce, setReconnectNonce] = useState(0);
  // Latest callback in a ref so we don't re-open the connection on each
  // render of the parent component. Updated via an effect to satisfy
  // react-hooks/refs (no ref mutation during render).
  const onEventRef = useRef(onEvent);
  useEffect(() => {
    onEventRef.current = onEvent;
  });

  useEffect(() => {
    if (!enabled) {
      // The cleanup of any previous run already closed the connection;
      // surface the closed state via a queued update so we don't write
      // setState synchronously inside the effect body.
      const handle = window.setTimeout(() => setStatus('closed'), 0);
      return () => window.clearTimeout(handle);
    }

    // Mock-mode short-circuit: subscribe to the in-memory dispatcher
    // and translate its events into the same shape the real branch
    // emits. ``searchId`` is the routing key.
    if (apiRuntime.useMockApi) {
      if (searchId === null) {
        const handle = window.setTimeout(() => setStatus('idle'), 0);
        return () => window.clearTimeout(handle);
      }
      // The setStatus calls below are deliberate: this hook acts as a
      // bridge between an external system (SSE / mock dispatcher) and
      // React state, which is exactly the case the React docs sanction
      // for setState-in-effect. Disabling the lint rule keeps the
      // transition synchronous so consumers don't briefly see 'idle'.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setStatus('open');
      const unsubscribe = subscribeMock(searchId, (mockEvent) => {
        const synthetic: SearchEvent = {
          eventType: mockEvent.eventType as SearchEventType,
          searchId: mockEvent.searchId,
          dossierId: mockEvent.dossierId ?? null,
          timestamp: mockEvent.timestamp,
          details: mockEvent.details,
        };
        onEventRef.current(synthetic, synthetic.eventType);
      });
      return () => {
        unsubscribe();
        setStatus('closed');
      };
    }

    if (!url) {
      const handle = window.setTimeout(() => setStatus('idle'), 0);
      return () => window.clearTimeout(handle);
    }

    // Same rationale as above — bridging an external system to React
    // state. The connecting → open / error transitions match SSE
    // lifecycle moments and need to surface synchronously.
    setStatus('connecting');
    setLastError(null);

    const headers: Record<string, string> = {};
    if (tokenStore.accessToken) {
      headers.Authorization = `Bearer ${tokenStore.accessToken}`;
    }

    // Cast: the polyfill's signature accepts a config object with
    // headers; the typings package surfaces this as ``EventSourceInit``
    // intersected with ``{ headers?: Record<string, string> }``.
    const source = new EventSourcePolyfill(url, {
      headers,
      heartbeatTimeout: 60_000,
    });

    // Delay (ms) before re-opening the stream after an error. Gives the
    // axios interceptor time to land a rotated token in ``tokenStore``
    // before we reconnect, and avoids a tight reconnect loop when the
    // backend is genuinely unreachable (the page is on its polling
    // fallback meanwhile).
    const RECONNECT_DELAY_MS = 3_000;
    let reconnectTimer: number | null = null;

    source.onopen = () => {
      setStatus('open');
    };
    source.onerror = (err) => {
      // EventSource errors are sparse — we surface the connection drop
      // as ``error`` so the page can flip to the polling fallback, then
      // schedule a reconnect that re-reads the (possibly rotated) token
      // by re-running this effect (#331).
      setStatus('error');
      setLastError(
        err instanceof Error ? err : new Error('event_stream_error'),
      );
      if (reconnectTimer === null) {
        reconnectTimer = window.setTimeout(() => {
          setReconnectNonce((n) => n + 1);
        }, RECONNECT_DELAY_MS);
      }
    };

    const types = eventTypes ?? DEFAULT_EVENT_TYPES;
    // The polyfill's typings expose ``addEventListener`` with a narrow
    // ``keyof EventSourceEventMap`` first parameter, but at runtime it
    // dispatches whatever event name the server sends. The cast unlocks
    // the backend's custom event types (``SEARCH_STARTED`` etc.) without
    // a wider typings change.
    const sourceAny = source as unknown as {
      addEventListener: (type: string, handler: (e: MessageEvent) => void) => void;
      removeEventListener: (
        type: string,
        handler: (e: MessageEvent) => void,
      ) => void;
    };
    const handlers: Array<{ type: string; handler: (e: MessageEvent) => void }> = [];
    for (const type of types) {
      const handler = (event: MessageEvent) => {
        try {
          const parsed = JSON.parse(event.data) as BackendSearchEvent;
          onEventRef.current(mapBackendEvent(parsed), type);
        } catch {
          // Defensive: a malformed event shouldn't break the stream.
          // The page already handles polling-fallback so a single
          // dropped event isn't load-bearing.
        }
      };
      sourceAny.addEventListener(type, handler);
      handlers.push({ type, handler });
    }

    return () => {
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      for (const { type, handler } of handlers) {
        sourceAny.removeEventListener(type, handler);
      }
      source.close();
      setStatus('closed');
    };
    // eventTypes deliberately by-reference: callers should pass a stable
    // array (or none) — re-rendering shouldn't reopen the stream.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url, searchId, enabled, reconnectNonce]);

  return { status, lastError };
}
