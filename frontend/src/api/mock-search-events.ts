import type {
  DossierClassification,
  DossierLifecycleState,
  DossierLifecycleStatusResponse,
  ScraperRunStatus,
  SearchResultsResponse,
  SearchResultsSourceSummary,
  SearchStatus,
  SearchStatusResponse,
  SearchWorkerStatus,
} from './types';

/**
 * Mock-API state machine for issues #14/#63/#64.
 *
 * The backend lifecycle is event-driven through Kafka → SSE; under
 * ``VITE_USE_MOCK_API=true`` we have neither a backend nor a Kafka
 * stream, so the page wires up the same SSE hook against an in-process
 * dispatcher exposed by this module. Each ``createSearch`` call seeds a
 * lifecycle in :data:`mockSearchLifecycles`; ``startMockProgress``
 * timers walk the search through SCRAPER_* and SEARCH_COMPLETED so the
 * progress page demos identically to a live run.
 *
 * Subscribers (the SSE hook in mock mode) call :func:`subscribeMock`;
 * the lifecycle ticks dispatch typed events into each registered
 * listener. No DOM globals — works under jsdom.
 */

const MOCK_SCRAPERS = ['DODF', 'Receita Federal', 'TJDFT'] as const;

type MockEventType =
  | 'SEARCH_STARTED'
  | 'SCRAPER_STARTED'
  | 'SCRAPER_COMPLETED'
  | 'SCRAPER_FAILED'
  | 'SEARCH_COMPLETED'
  | 'DOSSIER_GENERATION_STARTED'
  | 'DOSSIER_GENERATION_COMPLETED';

export interface MockEvent {
  eventType: MockEventType;
  searchId: number;
  dossierId?: number | null;
  timestamp: string;
  details: Record<string, unknown>;
}

interface MockSearchLifecycle {
  searchId: number;
  status: SearchStatus;
  workers: Record<string, SearchWorkerStatus>;
  dossier: DossierLifecycleStatusResponse;
  // Active timers keyed by phase so we can clear on teardown.
  timers: number[];
}

type MockListener = (event: MockEvent) => void;

const lifecycles = new Map<number, MockSearchLifecycle>();
const listeners = new Map<number, Set<MockListener>>();

function emit(searchId: number, event: MockEvent): void {
  const set = listeners.get(searchId);
  if (!set) {
    return;
  }
  for (const listener of set) {
    try {
      listener(event);
    } catch {
      // Defensive: a thrown listener mustn't break the dispatcher loop.
      // The page surfaces its own errors via the React error boundary.
    }
  }
}

function nowIso(): string {
  return new Date().toISOString();
}

function ensureLifecycle(searchId: number): MockSearchLifecycle {
  const existing = lifecycles.get(searchId);
  if (existing) {
    return existing;
  }
  const cycle: MockSearchLifecycle = {
    searchId,
    status: 'running',
    workers: Object.fromEntries(
      MOCK_SCRAPERS.map((name) => [name, { status: 'PENDING' as ScraperRunStatus }]),
    ),
    dossier: {
      searchId,
      state: 'pending',
      dossierId: null,
      classification: null,
      sha256: null,
      createdAt: null,
    },
    timers: [],
  };
  lifecycles.set(searchId, cycle);
  startMockProgress(cycle);
  return cycle;
}

function startMockProgress(cycle: MockSearchLifecycle): void {
  // Schedule a deterministic walk through PENDING → RUNNING → SUCCESS.
  // Spaced wide enough that a human watching the page sees the cards
  // tick over; tight enough that automated tests can fast-forward via
  // ``vi.useFakeTimers``.
  const stagger = 600;
  emit(cycle.searchId, {
    eventType: 'SEARCH_STARTED',
    searchId: cycle.searchId,
    timestamp: nowIso(),
    details: { mock: true },
  });

  MOCK_SCRAPERS.forEach((name, idx) => {
    const start = window.setTimeout(() => {
      cycle.workers[name] = { status: 'RUNNING' };
      emit(cycle.searchId, {
        eventType: 'SCRAPER_STARTED',
        searchId: cycle.searchId,
        timestamp: nowIso(),
        details: { scraper: name },
      });
    }, stagger * (idx + 1));
    cycle.timers.push(start);

    const finish = window.setTimeout(
      () => {
        // The third scraper "fails" to exercise the FAILURE colour and
        // partial-completion path the issue ACs call out.
        if (name === 'TJDFT') {
          cycle.workers[name] = { status: 'FAILURE', error: 'timeout' };
          emit(cycle.searchId, {
            eventType: 'SCRAPER_FAILED',
            searchId: cycle.searchId,
            timestamp: nowIso(),
            details: { scraper: name, error: 'timeout' },
          });
        } else {
          const count = name === 'DODF' ? 12 : 3;
          cycle.workers[name] = { status: 'SUCCESS', resultCount: count };
          emit(cycle.searchId, {
            eventType: 'SCRAPER_COMPLETED',
            searchId: cycle.searchId,
            timestamp: nowIso(),
            details: { scraper: name, resultCount: count },
          });
        }
      },
      stagger * (idx + 1) + 1500,
    );
    cycle.timers.push(finish);
  });

  const completionDelay = stagger * MOCK_SCRAPERS.length + 2200;
  const completion = window.setTimeout(() => {
    cycle.status = 'partial';
    emit(cycle.searchId, {
      eventType: 'SEARCH_COMPLETED',
      searchId: cycle.searchId,
      timestamp: nowIso(),
      details: { partial: true },
    });
  }, completionDelay);
  cycle.timers.push(completion);
}

export function subscribeMock(
  searchId: number,
  listener: MockListener,
): () => void {
  let set = listeners.get(searchId);
  if (!set) {
    set = new Set();
    listeners.set(searchId, set);
  }
  set.add(listener);
  // Kick off the lifecycle on first subscriber so a page that mounts
  // long after createSearch() still sees events.
  ensureLifecycle(searchId);
  return () => {
    const current = listeners.get(searchId);
    if (!current) {
      return;
    }
    current.delete(listener);
    if (current.size === 0) {
      listeners.delete(searchId);
    }
  };
}

export function getMockSearchStatus(
  searchId: number,
): SearchStatusResponse {
  const cycle = ensureLifecycle(searchId);
  return {
    searchId,
    status: cycle.status,
    fetchedAt: nowIso(),
    workers: { ...cycle.workers },
    auditTrail: [
      {
        action: 'search.orchestrate.dispatch',
        actor: 'mock',
        createdAt: nowIso(),
        payload: { mock: true },
      },
    ],
  };
}

/**
 * Issue #56 — synthesised person rows covering each confidence band so
 * the mock-mode build (and the Playwright baselines) renders the high
 * (≥0.70 green), medium (0.40–0.69 amber), and low (<0.40 red) badges.
 */
const MOCK_PERSONS_FIXTURE = [
  {
    id: 7001,
    fullName: 'João da Silva',
    firstName: 'João',
    surname: 'Silva',
    aliases: ['João S.', 'J. Silva'],
    phones: ['(61) 99999-1234'],
    emails: ['joao@example.com'],
    addresses: ['SQN 308 Bloco B Apt. 401, Brasília — DF'],
    confidenceScore: 0.94,
    sources: ['dodf', 'receita federal', 'jusbrasil'],
    createdAt: '2026-04-28T14:30:00.000Z',
  },
  {
    id: 7002,
    fullName: 'Maria Souza',
    firstName: 'Maria',
    surname: 'Souza',
    aliases: [],
    phones: ['(61) 98888-2222'],
    emails: [],
    addresses: [],
    confidenceScore: 0.82,
    sources: ['dodf', 'jusbrasil'],
    createdAt: '2026-04-28T14:30:00.000Z',
  },
  {
    id: 7003,
    fullName: 'Lucas Pereira',
    firstName: 'Lucas',
    surname: 'Pereira',
    aliases: [],
    phones: [],
    emails: ['lucas@example.com'],
    addresses: [],
    confidenceScore: 0.62,
    sources: ['dodf'],
    createdAt: '2026-04-28T14:30:00.000Z',
  },
  {
    id: 7004,
    fullName: 'Ana Carolina',
    firstName: 'Ana',
    surname: 'Carolina',
    aliases: ['Ana C.'],
    phones: [],
    emails: [],
    addresses: [],
    confidenceScore: 0.38,
    sources: ['jusbrasil'],
    createdAt: '2026-04-28T14:30:00.000Z',
  },
  {
    id: 7005,
    fullName: 'Anônimo',
    firstName: null,
    surname: null,
    aliases: [],
    phones: [],
    emails: ['anon@temp.com'],
    addresses: [],
    confidenceScore: 0.18,
    sources: [],
    createdAt: '2026-04-28T14:30:00.000Z',
  },
] as const;

export function getMockSearchResults(
  searchId: number,
): SearchResultsResponse {
  const cycle = ensureLifecycle(searchId);
  const sources: SearchResultsSourceSummary[] = MOCK_SCRAPERS.map((name) => {
    const worker = cycle.workers[name];
    if (worker.status === 'SUCCESS') {
      return {
        name,
        resultCount: worker.resultCount ?? 0,
        status: 'success',
      };
    }
    if (worker.status === 'FAILURE') {
      return { name, resultCount: 0, status: 'failed' };
    }
    return { name, resultCount: 0, status: 'pending' };
  });
  const totalResults = sources.reduce((sum, s) => sum + s.resultCount, 0);
  return {
    searchId,
    status: cycle.status,
    sources,
    totalResults,
    persons: MOCK_PERSONS_FIXTURE.map((p) => ({
      ...p,
      aliases: [...p.aliases],
      phones: [...p.phones],
      emails: [...p.emails],
      addresses: [...p.addresses],
      sources: [...p.sources],
    })),
    raw: { mock: true },
  };
}

export function startMockDossierGeneration(
  searchId: number,
  classification: DossierClassification,
  finalDossierId = 6000 + searchId,
): void {
  const cycle = ensureLifecycle(searchId);
  cycle.dossier = {
    searchId,
    state: 'draft',
    dossierId: null,
    classification,
    sha256: null,
    createdAt: null,
  };
  emit(searchId, {
    eventType: 'DOSSIER_GENERATION_STARTED',
    searchId,
    timestamp: nowIso(),
    details: { classification },
  });

  const finalise = window.setTimeout(() => {
    const final: DossierLifecycleStatusResponse = {
      searchId,
      state: 'final' as DossierLifecycleState,
      dossierId: finalDossierId,
      classification,
      sha256: 'a1b2c3d4e5f6mockhashvalue00000000',
      createdAt: nowIso(),
    };
    cycle.dossier = final;
    emit(searchId, {
      eventType: 'DOSSIER_GENERATION_COMPLETED',
      searchId,
      dossierId: finalDossierId,
      timestamp: nowIso(),
      details: { sha256: final.sha256 },
    });
  }, 1800);
  cycle.timers.push(finalise);
}

export function getMockDossierLifecycleStatus(
  searchId: number,
): DossierLifecycleStatusResponse {
  const cycle = ensureLifecycle(searchId);
  return { ...cycle.dossier };
}

/** Test helper — clears all lifecycles + timers between specs. */
export function _resetMockSearchEvents(): void {
  for (const cycle of lifecycles.values()) {
    cycle.timers.forEach((id) => window.clearTimeout(id));
  }
  lifecycles.clear();
  listeners.clear();
}
