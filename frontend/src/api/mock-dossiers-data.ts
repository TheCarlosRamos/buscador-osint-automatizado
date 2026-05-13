import type {
  DossierDetail,
  DossierEvidenceItem,
  DossierSourceItem,
  DossierStatus,
  PersonResult,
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

function buildEvidence(
  dossierId: string,
  count: number,
): DossierEvidenceItem[] {
  return Array.from({ length: count }, (_, j) => {
    const id = `${dossierId}-ev-${j + 1}`;
    return {
      id,
      title: `Evidencia ${j + 1} — captura e metadados`,
      sha256: pseudoSha256(`${id}-content-v1`),
      // Issue #232 — empty by default in the mock catalog; specific
      // dossiers can override to render the multi-person attribution
      // case when its renderer ships.
      personIds: [],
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
      versionNumber: 1,
      isLatestVersion: true,
      supersedesDossierId: null,
      revisionMetadata: {},
      createdAt: created.toISOString(),
      inquiryNumber,
      searchTerms: terms,
      status: pickStatus(i),
      createdByAgentName: AGENTS[i % AGENTS.length],
      generatedById: MOCK_OWNER_CYCLE[i % MOCK_OWNER_CYCLE.length],
      evidenceItems: buildEvidence(id, 2 + (i % 3)),
      sources: buildSources(i),
      persons: buildPersons(i),
      versions: [
        {
          id,
          versionNumber: 1,
          status: pickStatus(i),
          backendStatus: pickStatus(i) === 'completed' ? 'FINAL' : 'DRAFT',
          isLatestVersion: true,
          createdAt: created.toISOString(),
          sha256: pseudoSha256(`${id}-pdf-v1`),
        },
      ],
    };
  });
}

export const MOCK_DOSSIER_DETAILS: MockDossierRecord[] =
  buildMockDossierDetails(42);
