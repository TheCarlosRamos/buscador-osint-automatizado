import { useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';

import { apiRuntime } from '../api/runtime';
import { useSession } from './use-session';

const ACTIVITY_EVENTS: ReadonlyArray<keyof WindowEventMap> = [
  'mousemove',
  'mousedown',
  'keydown',
  'touchstart',
  'scroll',
  'focus',
];

/**
 * Auto-logout after a period of inactivity (closes #85).
 *
 * Mounted inside the protected layout. Listens for user activity and resets
 * the idle timer; when it expires, calls signOut() and redirects to /login.
 *
 * Threshold from `apiRuntime.inactivityTimeoutMs` (default 30 min, override
 * via VITE_INACTIVITY_TIMEOUT_MS for QA / lower-environment testing).
 */
export function useInactivityTimeout(): void {
  const { signOut, isAuthenticated } = useSession();
  const navigate = useNavigate();
  const timeoutRef = useRef<number | null>(null);

  useEffect(() => {
    if (!isAuthenticated) {
      return;
    }

    const trigger = () => {
      void (async () => {
        await signOut();
        navigate('/login', { replace: true });
      })();
    };

    const reset = () => {
      if (timeoutRef.current !== null) {
        window.clearTimeout(timeoutRef.current);
      }
      timeoutRef.current = window.setTimeout(
        trigger,
        apiRuntime.inactivityTimeoutMs,
      );
    };

    reset();
    for (const evt of ACTIVITY_EVENTS) {
      window.addEventListener(evt, reset, { passive: true });
    }

    return () => {
      if (timeoutRef.current !== null) {
        window.clearTimeout(timeoutRef.current);
        timeoutRef.current = null;
      }
      for (const evt of ACTIVITY_EVENTS) {
        window.removeEventListener(evt, reset);
      }
    };
  }, [isAuthenticated, signOut, navigate]);
}
