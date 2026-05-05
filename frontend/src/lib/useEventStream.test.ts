import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api/runtime', () => ({
  apiRuntime: { useMockApi: true },
}));

import { _resetMockSearchEvents } from '../api/mock-search-events';
import { useEventStream } from './useEventStream';

describe('useEventStream — mock branch', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    _resetMockSearchEvents();
    vi.useRealTimers();
  });

  it('subscribes to the in-memory dispatcher and forwards events', () => {
    const onEvent = vi.fn();
    const { result } = renderHook(() =>
      useEventStream({
        url: '/api/events/stream?search_id=42',
        searchId: 42,
        onEvent,
      }),
    );

    expect(result.current.status).toBe('open');

    // The mock lifecycle starts with SEARCH_STARTED synchronously, and
    // SCRAPER_STARTED/COMPLETED at delayed intervals. Advance the
    // fake timers to drain the schedule.
    act(() => {
      vi.advanceTimersByTime(10_000);
    });

    const eventTypes = onEvent.mock.calls.map((call) => call[1]);
    expect(eventTypes).toContain('SEARCH_STARTED');
    expect(eventTypes).toContain('SCRAPER_STARTED');
    expect(eventTypes).toContain('SCRAPER_COMPLETED');
    expect(eventTypes).toContain('SEARCH_COMPLETED');
  });

  it('cleans up subscription on unmount', () => {
    const onEvent = vi.fn();
    const { unmount, result } = renderHook(() =>
      useEventStream({
        url: '/api/events/stream?search_id=99',
        searchId: 99,
        onEvent,
      }),
    );
    expect(result.current.status).toBe('open');
    unmount();
    // After unmount, advancing time must NOT deliver further events.
    onEvent.mockClear();
    act(() => {
      vi.advanceTimersByTime(10_000);
    });
    expect(onEvent).not.toHaveBeenCalled();
  });

  it('stays closed when disabled', () => {
    const onEvent = vi.fn();
    const { result } = renderHook(() =>
      useEventStream({
        url: '/api/events/stream?search_id=1',
        searchId: 1,
        enabled: false,
        onEvent,
      }),
    );
    // The hook queues the closed-state transition via setTimeout(0) to
    // avoid the react-hooks/set-state-in-effect lint rule firing on a
    // synchronous setStatus inside the effect body.
    act(() => {
      vi.advanceTimersByTime(0);
    });
    expect(result.current.status).toBe('closed');
    expect(onEvent).not.toHaveBeenCalled();
  });

  it('stays idle until searchId is provided', () => {
    const onEvent = vi.fn();
    const { result } = renderHook(() =>
      useEventStream({
        url: null,
        searchId: null,
        onEvent,
      }),
    );
    expect(result.current.status).toBe('idle');
    expect(onEvent).not.toHaveBeenCalled();
  });
});
