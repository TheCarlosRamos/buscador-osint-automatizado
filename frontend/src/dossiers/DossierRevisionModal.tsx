import { useMemo, useState, type FormEvent } from 'react';

import { Alert, Button } from '../design-system/components';
import type {
  DossierCollectionResultItem,
  DossierDetail,
  DossierEvidenceItem,
  PersonResult,
  SourceConsultStatus,
} from '../api/types';
import {
  formatDateTimePt,
  sourceConsultLabel,
} from './dossier-present';

type RevisionTab = 'targets' | 'sources';

export interface ConfirmDossierRevisionPayload {
  justification: string;
  excludedEvidenceIds: string[];
  excludedResultIds: string[];
}

export interface DossierRevisionModalProps {
  detail: DossierDetail;
  submitting: boolean;
  error: string | null;
  onClose: () => void;
  onConfirm: (payload: ConfirmDossierRevisionPayload) => Promise<void>;
}

interface RevisionGroup {
  id: string;
  title: string;
  subtitle?: string;
  evidenceItems: DossierEvidenceItem[];
  collectionResults: DossierCollectionResultItem[];
}

function statusChipClass(status: SourceConsultStatus): string {
  return `dossiers-chip dossiers-chip--${status}`;
}

function toggleId(current: string[], id: string): string[] {
  return current.includes(id)
    ? current.filter((item) => item !== id)
    : [...current, id];
}

function belongsToPerson(ids: string[], personId: string | null): boolean {
  if (personId === null) {
    return ids.length === 0;
  }
  return ids.includes(personId);
}

function personSubtitle(person: PersonResult): string {
  const parts = [
    person.aliases[0],
    person.emails[0],
    person.phones[0],
    person.sources.length > 0 ? person.sources.join(', ') : undefined,
  ].filter(Boolean);
  return parts.join(' · ');
}

function buildTargetGroups(detail: DossierDetail): RevisionGroup[] {
  const groups = detail.persons.map((person) => {
    const personId = String(person.id);
    return {
      id: `person-${personId}`,
      title: person.fullName,
      subtitle: personSubtitle(person),
      evidenceItems: detail.evidenceItems.filter((item) =>
        belongsToPerson(item.personIds, personId),
      ),
      collectionResults: detail.collectionResults.filter((item) =>
        belongsToPerson(item.personIds, personId),
      ),
    };
  });

  groups.push({
    id: 'person-unassigned',
    title: 'Sem pessoa vinculada',
    subtitle: 'Itens preservados no dossiê sem atribuição direta a uma entidade.',
    evidenceItems: detail.evidenceItems.filter((item) =>
      belongsToPerson(item.personIds, null),
    ),
    collectionResults: detail.collectionResults.filter((item) =>
      belongsToPerson(item.personIds, null),
    ),
  });

  return groups.filter(
    (group) =>
      group.evidenceItems.length > 0 || group.collectionResults.length > 0,
  );
}

function ensureSourceGroup(
  groups: Map<string, RevisionGroup>,
  name: string,
): RevisionGroup {
  const found = groups.get(name);
  if (found) {
    return found;
  }
  const created: RevisionGroup = {
    id: `source-${name.toLowerCase().replace(/\s+/g, '-')}`,
    title: name,
    evidenceItems: [],
    collectionResults: [],
  };
  groups.set(name, created);
  return created;
}

function buildSourceGroups(detail: DossierDetail): RevisionGroup[] {
  const groups = new Map<string, RevisionGroup>();
  for (const evidence of detail.evidenceItems) {
    ensureSourceGroup(groups, evidence.title).evidenceItems.push(evidence);
  }
  for (const result of detail.collectionResults) {
    ensureSourceGroup(groups, result.sourceName).collectionResults.push(result);
  }
  return Array.from(groups.values());
}

export function DossierRevisionModal({
  detail,
  submitting,
  error,
  onClose,
  onConfirm,
}: DossierRevisionModalProps) {
  const [tab, setTab] = useState<RevisionTab>('targets');
  const [excludedEvidenceIds, setExcludedEvidenceIds] = useState<string[]>([]);
  const [excludedResultIds, setExcludedResultIds] = useState<string[]>([]);
  const [justification, setJustification] = useState('');
  const [expandedResultIds, setExpandedResultIds] = useState<string[]>([]);
  const [lightboxEvidence, setLightboxEvidence] =
    useState<DossierEvidenceItem | null>(null);

  const targetGroups = useMemo(() => buildTargetGroups(detail), [detail]);
  const sourceGroups = useMemo(() => buildSourceGroups(detail), [detail]);
  const groups = tab === 'targets' ? targetGroups : sourceGroups;
  const excludedEvidenceSet = useMemo(
    () => new Set(excludedEvidenceIds),
    [excludedEvidenceIds],
  );
  const excludedResultSet = useMemo(
    () => new Set(excludedResultIds),
    [excludedResultIds],
  );
  const selectedCount = excludedEvidenceIds.length + excludedResultIds.length;
  const totalItems = detail.evidenceItems.length + detail.collectionResults.length;
  const canConfirm = justification.trim().length > 0 && !submitting;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canConfirm) {
      return;
    }
    await onConfirm({
      justification: justification.trim(),
      excludedEvidenceIds,
      excludedResultIds,
    });
  }

  function renderEvidence(item: DossierEvidenceItem, index: number) {
    const excluded = excludedEvidenceSet.has(item.id);
    return (
      <article
        key={item.id}
        className={`revision-evidence ${excluded ? 'revision-item--excluded' : ''}`}
      >
        <button
          type="button"
          className="revision-evidence__preview"
          onClick={() => setLightboxEvidence(item)}
          aria-label={`Ampliar evidência ${item.title}`}
        >
          {item.previewUrl ? (
            <img src={item.previewUrl} alt={`Miniatura de ${item.title}`} />
          ) : (
            <span>Sem miniatura</span>
          )}
        </button>
        <div className="revision-evidence__body">
          <p className="revision-item__title">
            {index + 1}. {item.title}
          </p>
          <p className="revision-item__mono">{item.sha256}</p>
          {item.createdAt ? (
            <p className="revision-item__meta">
              {formatDateTimePt(item.createdAt)}
            </p>
          ) : null}
        </div>
        <Button
          type="button"
          variant={excluded ? 'secondary' : 'danger'}
          size="sm"
          onClick={() =>
            setExcludedEvidenceIds((current) => toggleId(current, item.id))
          }
        >
          {excluded ? 'Desfazer' : 'Remover'}
        </Button>
      </article>
    );
  }

  function renderResult(item: DossierCollectionResultItem) {
    const excluded = excludedResultSet.has(item.id);
    const expanded = expandedResultIds.includes(item.id);
    const fields =
      item.summaryFields.length > 0
        ? item.summaryFields
        : [{ label: 'Fonte', value: item.sourceName }];

    return (
      <article
        key={item.id}
        className={`revision-result ${excluded ? 'revision-item--excluded' : ''}`}
      >
        <div className="revision-result__head">
          <div>
            <p className="revision-item__title">{item.title}</p>
            {item.subtitle ? (
              <p className="revision-item__meta">{item.subtitle}</p>
            ) : null}
          </div>
          <span className={statusChipClass(item.status)}>
            {sourceConsultLabel(item.status)}
          </span>
        </div>
        <dl className="revision-result__fields">
          {fields.slice(0, 4).map((field) => (
            <div key={`${item.id}-${field.label}`}>
              <dt>{field.label}</dt>
              <dd>{field.value}</dd>
            </div>
          ))}
        </dl>
        {item.collectedAt ? (
          <p className="revision-item__meta">
            Coletado em {formatDateTimePt(item.collectedAt)}
          </p>
        ) : null}
        <div className="revision-result__actions">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() =>
              setExpandedResultIds((current) => toggleId(current, item.id))
            }
          >
            {expanded ? 'Ocultar dados técnicos' : 'Ver dados técnicos'}
          </Button>
          <Button
            type="button"
            variant={excluded ? 'secondary' : 'danger'}
            size="sm"
            onClick={() =>
              setExcludedResultIds((current) => toggleId(current, item.id))
            }
          >
            {excluded ? 'Desfazer' : 'Remover'}
          </Button>
        </div>
        {expanded ? (
          <pre className="revision-technical">
            {JSON.stringify(item.technicalData, null, 2)}
          </pre>
        ) : null}
      </article>
    );
  }

  return (
    <div className="admin-modal-backdrop revision-modal-backdrop">
      <form
        className="admin-modal revision-modal"
        onSubmit={(event) => void handleSubmit(event)}
        role="dialog"
        aria-modal="true"
        aria-labelledby="revision-modal-title"
      >
        <header className="admin-modal__header revision-modal__header">
          <div>
            <h2 id="revision-modal-title" className="admin-modal__title">
              Revisar Dossiê
            </h2>
            <p className="revision-modal__subtitle">
              {totalItems} itens disponíveis para avaliação
            </p>
          </div>
          <Button type="button" variant="ghost" size="sm" onClick={onClose}>
            Fechar
          </Button>
        </header>

        <div className="revision-tabs" role="tablist" aria-label="Agrupamento">
          <button
            type="button"
            className={`revision-tab ${tab === 'targets' ? 'revision-tab--active' : ''}`}
            onClick={() => setTab('targets')}
            aria-pressed={tab === 'targets'}
          >
            Pessoas/Alvos
          </button>
          <button
            type="button"
            className={`revision-tab ${tab === 'sources' ? 'revision-tab--active' : ''}`}
            onClick={() => setTab('sources')}
            aria-pressed={tab === 'sources'}
          >
            Fontes
          </button>
        </div>

        <div className="admin-modal__body revision-modal__body">
          {error ? (
            <Alert tone="error" title="Erro ao solicitar revisão">
              {error}
            </Alert>
          ) : null}

          {groups.length === 0 ? (
            <div className="dossiers-empty">
              <h3 className="dossiers-empty__title">Nenhum item revisável</h3>
              <p className="dossiers-empty__body">
                Este dossiê não possui evidências ou resultados disponíveis na
                resposta atual da API.
              </p>
            </div>
          ) : null}

          {groups.map((group) => (
            <details key={group.id} className="revision-group" open>
              <summary>
                <span>{group.title}</span>
                <small>
                  {group.evidenceItems.length} evidências ·{' '}
                  {group.collectionResults.length} resultados
                </small>
              </summary>
              {group.subtitle ? (
                <p className="revision-group__subtitle">{group.subtitle}</p>
              ) : null}
              {group.evidenceItems.length > 0 ? (
                <div className="revision-section">
                  <h3>Evidências</h3>
                  <div className="revision-evidence-grid">
                    {group.evidenceItems.map(renderEvidence)}
                  </div>
                </div>
              ) : null}
              {group.collectionResults.length > 0 ? (
                <div className="revision-section">
                  <h3>Resultados de coleta</h3>
                  <div className="revision-results-grid">
                    {group.collectionResults.map(renderResult)}
                  </div>
                </div>
              ) : null}
            </details>
          ))}
        </div>

        <footer className="revision-actionbar">
          <p>
            <strong>{selectedCount}</strong>{' '}
            {selectedCount === 1
              ? 'item selecionado para remoção'
              : 'itens selecionados para remoção'}
          </p>
          <label className="revision-justification" htmlFor="revision-justification">
            Justificativa da Revisão
            <textarea
              id="revision-justification"
              value={justification}
              onChange={(event) => setJustification(event.target.value)}
              required
              rows={3}
              placeholder="Ex: Remoção de resultados fora de escopo."
            />
          </label>
          <Button type="submit" variant="gold" loading={submitting} disabled={!canConfirm}>
            Confirmar Revisão
          </Button>
        </footer>
      </form>

      {lightboxEvidence ? (
        <div
          className="revision-lightbox"
          role="dialog"
          aria-modal="true"
          aria-label={`Visualizacao ampliada de ${lightboxEvidence.title}`}
        >
          <div className="revision-lightbox__panel">
            <div className="revision-lightbox__head">
              <p>{lightboxEvidence.title}</p>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setLightboxEvidence(null)}
              >
                Fechar
              </Button>
            </div>
            {lightboxEvidence.previewUrl ? (
              <img
                src={lightboxEvidence.previewUrl}
                alt={`Imagem ampliada de ${lightboxEvidence.title}`}
              />
            ) : (
              <div className="revision-lightbox__empty">Sem miniatura</div>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}
