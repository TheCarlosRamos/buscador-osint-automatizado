import type {
  DossierCollectionResultItem,
  DossierDetail,
  DossierEvidenceItem,
  DossierRevisionAcceptedResponse,
  DossierSourceItem,
  DossierStatus,
  DossierVersionHistoryItem,
  PersonResult,
  ReviseDossierRequest,
  SourceConsultStatus,
} from './types';

/**
 * Mock-only extension of ``DossierDetail`` carrying the FK that the real
 * backend stores in ``Dossier.generated_by``. The frontend doesn't expose
 * this column on the public API surface (the user-facing UI only sees
 * ``createdByAgentName``); we keep the ID internal to mock fixtures so the
 * mock branch of ``listDossiers`` / ``getDossierById`` can apply the same
 * RBAC rule the real service applies in PostgreSQL (issue #15).
 */
export interface MockDossierRecord extends DossierDetail {
  generatedById: number;
}

/**
 * Mock user IDs that own dossiers, cycled across the catalogue so each role
 * has a deterministic, predictable share of records:
 *
 * - id 1 = ADMINISTRATOR (admin@pcdf.example.com)
 * - id 2 = INVESTIGATOR  (investigator@pcdf.example.com)
 * - id 3 = SUPERVISOR    (supervisor@pcdf.example.com)
 *
 * The cycle keeps page-1 of the date-desc-sorted listing populated for every
 * role: with 42 records and a 3-cycle, each role owns 14 dossiers.
 */
const MOCK_OWNER_CYCLE: readonly number[] = [1, 2, 3] as const;

const AGENTS = [
  'Ana Silva',
  'Bruno Costa',
  'Carla Mendes',
  'Diego Araujo',
  'Elena Rocha',
  'Felipe Nunes',
];

const SOURCE_CATALOG: { name: string; weights: SourceConsultStatus[] }[] = [
  {
    name: 'Portal da Transparencia',
    weights: ['success', 'success', 'failed'],
  },
  { name: 'Diario Oficial do DF', weights: ['success', 'skipped'] },
  {
    name: 'CNPJ — Receita Federal (consulta publica)',
    weights: ['success', 'pending'],
  },
  { name: 'Tribunal de Justica — processos', weights: ['success', 'failed'] },
  { name: 'Google Public Data', weights: ['success', 'failed', 'skipped'] },
  { name: 'Consulta CEP / enderecos', weights: ['success'] },
];

function pseudoSha256(seed: string): string {
  let h = 0x811c9dc5;
  for (let i = 0; i < seed.length; i += 1) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  const hex: string[] = [];
  for (let b = 0; b < 32; b += 1) {
    h = Math.imul(h ^ (h >>> 15), h | 1);
    hex.push(((h >>> 0) % 256).toString(16).padStart(2, '0'));
  }
  return hex.join('').padEnd(64, '0').slice(0, 64);
}

function pickStatus(index: number): DossierStatus {
  const cycle: DossierStatus[] = ['completed', 'in_progress', 'failed'];
  return cycle[index % cycle.length];
}

function mockEvidencePreviewUrl(seed: string, label: string): string {
  const hue =
    Math.abs(seed.split('').reduce((sum, char) => sum + char.charCodeAt(0), 0)) %
    360;
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="480" height="320" viewBox="0 0 480 320"><rect width="480" height="320" fill="hsl(${hue} 35% 18%)"/><rect x="30" y="30" width="420" height="260" rx="12" fill="hsl(${hue} 42% 26%)" stroke="hsl(${hue} 56% 62%)" stroke-width="3"/><text x="48" y="86" fill="white" font-family="Arial" font-size="28" font-weight="700">${label}</text><text x="48" y="142" fill="white" opacity="0.82" font-family="Arial" font-size="18">Captura OSINT simulada</text><path d="M48 220h250M48 250h180" stroke="white" stroke-opacity="0.65" stroke-width="10" stroke-linecap="round"/></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

function buildEvidence(
  dossierId: string,
  row: number,
  count: number,
): DossierEvidenceItem[] {
  return Array.from({ length: count }, (_, j) => {
    const id = `${dossierId}-ev-${j + 1}`;
    const personId = 9001 + ((row + j) % 3);
    return {
      id,
      title: `Evidencia ${j + 1} — captura e metadados`,
      sha256: pseudoSha256(`${id}-content-v1`),
      sourceUrl: `https://osint.example.test/evidences/${id}`,
      contentType: j % 2 === 0 ? 'image/png' : 'application/pdf',
      previewUrl: mockEvidencePreviewUrl(id, `Evidencia ${j + 1}`),
      createdAt: new Date(
        Date.UTC(2026, 3, 28 - row, 10 + j, 15, 0),
      ).toISOString(),
      // Issue #232 — empty by default in the mock catalog; specific
      // dossiers can override to render the multi-person attribution
      // case when its renderer ships.
      personIds: row % 4 === 3 ? [] : [String(personId)],
    };
  });
}

function buildCollectionResults(row: number): DossierCollectionResultItem[] {
  const names = ['Receita Federal', 'Diario Oficial', 'Jusbrasil'];
  return names.map((sourceName, idx) => {
    const id = `res-${row + 1}-${idx + 1}`;
    const personId = 9001 + ((row + idx) % 3);
    const cpf = `${String(100 + row).padStart(3, '0')}.${String(
      200 + idx,
    ).padStart(3, '0')}.***-**`;
    const status: SourceConsultStatus =
      idx === 2 && row % 3 === 0 ? 'pending' : 'success';
    const name =
      idx === 0
        ? 'Joao da Silva'
        : idx === 1
          ? 'Maria Souza'
          : 'Entidade relacionada';
    return {
      id,
      sourceName,
      status,
      title: name,
      subtitle: idx === 0 ? cpf : `Registro ${row + 1}-${idx + 1}`,
      summaryFields: [
        { label: 'Nome', value: name },
        { label: 'CPF', value: cpf },
        {
          label: 'Status',
          value: status === 'success' ? 'Consolidado' : 'Pendente',
        },
      ],
      technicalData: {
        nome: name,
        cpf,
        status,
        fonte: sourceName,
        protocolo: `MOCK-${row + 1}-${idx + 1}`,
      },
      personIds: row % 4 === 3 ? [] : [String(personId)],
      collectedAt: new Date(
        Date.UTC(2026, 3, 28 - row, 11 + idx, 20, 0),
      ).toISOString(),
    };
  });
}

function buildSources(row: number): DossierSourceItem[] {
  return SOURCE_CATALOG.map((entry, idx) => {
    const w = entry.weights[(row + idx) % entry.weights.length];
    return {
      id: `src-${row}-${idx}`,
      name: entry.name,
      status: w,
      detail:
        w === 'failed'
          ? 'Timeout na origem (simulado).'
          : w === 'skipped'
            ? 'Fora do escopo configurado.'
            : undefined,
    };
  });
}

/**
 * Issue #220 — synthesised entities-extracted rows so the dossier-detail
 * Playwright baselines exercise the same confidence-band rendering the
 * search-results page does. ``row`` cycles the persons across dossiers
 * so adjacent rows render visibly different content.
 */
function buildPersons(row: number): PersonResult[] {
  const seedDate = '2026-04-28T14:30:00.000Z';
  const catalog: PersonResult[] = [
    {
      id: 9001,
      fullName: 'João da Silva',
      firstName: 'João',
      surname: 'Silva',
      aliases: ['João S.'],
      phones: ['(61) 99999-1234'],
      emails: ['joao@example.com'],
      addresses: [],
      confidenceScore: 0.94,
      sources: ['dodf', 'receita federal', 'jusbrasil'],
      createdAt: seedDate,
    },
    {
      id: 9002,
      fullName: 'Maria Souza',
      firstName: 'Maria',
      surname: 'Souza',
      aliases: [],
      phones: [],
      emails: ['maria@example.com'],
      addresses: [],
      confidenceScore: 0.62,
      sources: ['dodf'],
      createdAt: seedDate,
    },
    {
      id: 9003,
      fullName: 'Anônimo',
      firstName: null,
      surname: null,
      aliases: [],
      phones: [],
      emails: [],
      addresses: [],
      confidenceScore: 0.18,
      sources: [],
      createdAt: seedDate,
    },
  ];
  // Every fourth dossier has no persons — exercises the empty-state
  // copy on the same panel so a regression in that branch is caught.
  if (row % 4 === 3) {
    return [];
  }
  return catalog;
}

export function buildMockDossierDetails(count: number): MockDossierRecord[] {
  return Array.from({ length: count }, (_, i) => {
    const id = `dos-${String(i + 1).padStart(4, '0')}`;
    const created = new Date(Date.UTC(2026, 3, 28, 12, 0, 0));
    created.setUTCDate(created.getUTCDate() - i);
    created.setUTCHours(8 + (i % 10), (i * 7) % 60, 0, 0);

    const inquiryNumber = `PCDF/2026/INQ-${String(1200 + i)}`;
    const terms =
      i % 4 === 0
        ? ['Acme Ltda', 'CNPJ', 'socio administrador']
        : i % 4 === 1
          ? ['fulano de tal', 'CPF mascarado', 'endereco']
          : i % 4 === 2
            ? ['veiculo', 'placa', 'RENAVAM']
            : ['email publico', 'dominio', 'whois'];

    return {
      id,
      searchId: 5000 + i,
      createdAt: created.toISOString(),
      inquiryNumber,
      searchTerms: terms,
      status: pickStatus(i),
      createdByAgentName: AGENTS[i % AGENTS.length],
      isLatestVersion: true,
      versionNumber: i % 5 === 0 ? 2 : 1,
      parentDossierId: i % 5 === 0 ? `${id}-v1` : null,
      generatedById: MOCK_OWNER_CYCLE[i % MOCK_OWNER_CYCLE.length],
      evidenceItems: buildEvidence(id, i, 2 + (i % 3)),
      collectionResults: buildCollectionResults(i),
      sources: buildSources(i),
      persons: buildPersons(i),
    };
  });
}

export const MOCK_DOSSIER_DETAILS: MockDossierRecord[] =
  buildMockDossierDetails(42);

let mockRevisionCounter = 1000;

function versionItemFromDetail(
  detail: DossierDetail,
  overrides?: Partial<DossierVersionHistoryItem>,
): DossierVersionHistoryItem {
  return {
    id: detail.id,
    searchId: detail.searchId,
    versionNumber: detail.versionNumber ?? 1,
    status: detail.status,
    isLatestVersion: detail.isLatestVersion,
    createdAt: detail.createdAt,
    createdByAgentName: detail.createdByAgentName,
    parentDossierId: detail.parentDossierId,
    omittedEvidenceCount: 0,
    omittedResultCount: 0,
    ...overrides,
  };
}

function buildSyntheticOriginalVersion(
  latest: DossierDetail,
): DossierVersionHistoryItem | null {
  if (!latest.parentDossierId || (latest.versionNumber ?? 1) <= 1) {
    return null;
  }
  const created = new Date(latest.createdAt);
  created.setUTCDate(created.getUTCDate() - 1);
  return {
    id: latest.parentDossierId,
    searchId: latest.searchId,
    versionNumber: (latest.versionNumber ?? 2) - 1,
    status: 'completed',
    isLatestVersion: false,
    createdAt: created.toISOString(),
    createdByAgentName: latest.createdByAgentName,
    parentDossierId: null,
    revisionJustification: 'Versao substituida por revisao posterior.',
    omittedEvidenceCount: 0,
    omittedResultCount: 0,
  };
}

export function getMockDossierVersionHistory(
  searchId: number,
  currentDossier?: DossierDetail,
): DossierVersionHistoryItem[] {
  const related = MOCK_DOSSIER_DETAILS.filter((item) => item.searchId === searchId);
  const basis = related[0] ?? currentDossier;
  if (!basis) {
    return [];
  }

  const explicit = related
    .map((item) =>
      versionItemFromDetail(item, {
        revisionJustification:
          item.isLatestVersion && (item.versionNumber ?? 1) > 1
            ? 'Remocao de resultados fora de escopo.'
            : undefined,
        omittedEvidenceCount:
          item.isLatestVersion && (item.versionNumber ?? 1) > 1 ? 1 : 0,
        omittedResultCount:
          item.isLatestVersion && (item.versionNumber ?? 1) > 1 ? 1 : 0,
      }),
    )
    .sort((a, b) => b.versionNumber - a.versionNumber);

  if (explicit.length === 0) {
    return [versionItemFromDetail(basis)];
  }

  const hasOriginal = explicit.some((item) => item.isLatestVersion === false);
  const synthetic = hasOriginal ? null : buildSyntheticOriginalVersion(basis);
  return synthetic ? [...explicit, synthetic] : explicit;
}

export function createMockDossierRevision(
  payload: ReviseDossierRequest,
): DossierRevisionAcceptedResponse {
  const current = MOCK_DOSSIER_DETAILS.find((item) => item.id === payload.dossierId);
  mockRevisionCounter += 1;
  const newId = `${payload.dossierId}-rev-${mockRevisionCounter}`;

  if (current) {
    current.isLatestVersion = false;
    const created = new Date(current.createdAt);
    created.setUTCMinutes(created.getUTCMinutes() + 15);
    MOCK_DOSSIER_DETAILS.push({
      ...current,
      id: newId,
      createdAt: created.toISOString(),
      status: 'in_progress',
      isLatestVersion: true,
      versionNumber: (current.versionNumber ?? 1) + 1,
      parentDossierId: current.id,
      evidenceItems: current.evidenceItems.filter(
        (item) => !payload.excludedEvidenceIds.includes(item.id),
      ),
      collectionResults: current.collectionResults.filter(
        (item) => !payload.excludedResultIds.includes(item.id),
      ),
    });
  }

  return {
    searchId: payload.searchId,
    dossierId: newId,
    revisedFromDossierId: payload.dossierId,
    statusUrl: `/api/dossiers/${payload.searchId}/status`,
    streamUrl: `/api/events/stream?search_id=${payload.searchId}`,
  };
}
