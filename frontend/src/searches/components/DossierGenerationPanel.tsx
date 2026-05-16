import { useState } from 'react';

import { Alert, Button, Card } from '../../design-system/components';
import {
  createDossier,
  getDossierDownloadUrl,
  getDossierStatusBySearchId,
} from '../../api/dossiers';
import {
  ApiError,
  DossierDownloadGoneError,
  DossierForbiddenError,
} from '../../api/errors';
import type {
  DossierClassification,
  DossierLifecycleState,
  DossierLifecycleStatusResponse,
} from '../../api/types';
import { apiRuntime } from '../../api/runtime';

import '../searches-pages.css';

export interface DossierGenerationPanelProps {
  searchId: number;
  /** Current lifecycle as observed by the page (SSE + polling). */
  state: DossierLifecycleState | 'idle' | 'failed';
  dossier: DossierLifecycleStatusResponse | null;
  /**
   * Called by the panel when the user clicks "Gerar Dossiê". The page
   * threads the request through so it can also register an SSE
   * subscription / polling timer for the dossier lifecycle.
   */
  onGenerationStarted: (
    classification: DossierClassification,
    accepted: { searchId: number; statusUrl: string; streamUrl: string },
  ) => void;
  onStatusRefreshed?: (status: DossierLifecycleStatusResponse) => void;
}

const CLASSIFICATIONS: { value: DossierClassification; label: string }[] = [
  { value: 'PUBLIC', label: 'Público' },
  { value: 'RESTRICTED', label: 'Restrito' },
  { value: 'CONFIDENTIAL', label: 'Confidencial' },
  { value: 'SECRET', label: 'Secreto' },
];

/**
 * Issues #14 / #63 / #64 — dossier generation panel anchored to a
 * completed (or partially completed) search. Three render branches:
 *
 * - **idle** — classification select + "Gerar Dossiê" button.
 * - **draft** — in-progress badge with explanatory copy.
 * - **final** — SHA-256 + "Baixar Dossiê" button (uses the existing
 *   ``/api/dossiers/{id}/pdf`` presigned-URL flow).
 */
export function DossierGenerationPanel({
  searchId,
  state,
  dossier,
  onGenerationStarted,
  onStatusRefreshed,
}: DossierGenerationPanelProps) {
  const [classification, setClassification] =
    useState<DossierClassification>('RESTRICTED');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);

  async function handleGenerate() {
    setSubmitting(true);
    setError(null);
    try {
      const accepted = await createDossier({ searchId, classification });
      onGenerationStarted(classification, accepted);
      // The page now owns the lifecycle subscription; the panel re-renders
      // through ``state`` / ``dossier`` props as the page updates them.
    } catch (caught) {
      const message =
        caught instanceof ApiError && caught.status === 409
          ? 'Já existe um dossiê para esta busca.'
          : caught instanceof ApiError && caught.status === 403
            ? 'Você não tem permissão para gerar este dossiê.'
            : 'Não foi possível iniciar a geração do dossiê. Tente novamente.';
      setError(message);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDownload() {
    if (!dossier?.dossierId) {
      return;
    }
    setDownloading(true);
    setError(null);
    try {
      const url = await getDossierDownloadUrl(String(dossier.dossierId));
      // Mock-mode returns a sentinel URL; the existing dossier-detail
      // page short-circuits to a Blob download. Here we keep behaviour
      // consistent with the production path: redirect the browser.
      if (apiRuntime.useMockApi) {
        // No-op — the sentinel URL isn't real. Real backend flow uses
        // ``window.location.assign`` like ``DossierDetailPage``.
      } else {
        window.location.assign(url.downloadUrl);
      }
    } catch (caught) {
      const message =
        caught instanceof DossierDownloadGoneError
          ? 'O arquivo do dossiê não está mais disponível. Gere novamente.'
          : caught instanceof DossierForbiddenError
            ? 'Você não tem permissão para baixar este dossiê.'
            : 'Não foi possível baixar o dossiê. Tente novamente.';
      setError(message);
    } finally {
      setDownloading(false);
    }
  }

  // Refresh button on demand so the user can manually re-check status
  // when the SSE stream is in fallback mode (5s polling will get there
  // too, but a manual nudge is friendlier UX while we're waiting).
  async function handleRefresh() {
    setError(null);
    try {
      const status = await getDossierStatusBySearchId(searchId);
      onStatusRefreshed?.(status);
    } catch {
      setError('Não foi possível atualizar o status. Tente novamente.');
    }
  }

  return (
    <Card>
      <h2 className="search-form__title" style={{ fontSize: 18 }}>
        Geração do dossiê
      </h2>
      <div className="dossier-panel">
        {error ? (
          <Alert tone="error" title="Erro">
            {error}
          </Alert>
        ) : null}

        {state === 'idle' || state === 'pending' ? (
          <div className="dossier-panel__row">
            <label>
              Classificação
              <select
                className="dossier-panel__select"
                value={classification}
                onChange={(e) =>
                  setClassification(e.target.value as DossierClassification)
                }
                disabled={submitting}
                aria-label="Classificação do dossiê"
              >
                {CLASSIFICATIONS.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>
            <Button
              type="button"
              variant="gold"
              loading={submitting}
              onClick={handleGenerate}
            >
              Gerar dossiê
            </Button>
          </div>
        ) : state === 'draft' ? (
          <div className="dossier-panel__row">
            <p className="scraper-status-card__count">
              ⏳ Gerando dossiê... (estado: rascunho)
            </p>
            <Button type="button" variant="secondary" onClick={handleRefresh}>
              Atualizar status
            </Button>
          </div>
        ) : state === 'final' ? (
          <div className="dossier-panel__row" style={{ flexDirection: 'column', alignItems: 'flex-start' }}>
            <p className="scraper-status-card__count">✓ Dossiê pronto</p>
            {dossier?.sha256 ? (
              <p className="dossier-panel__sha">SHA-256: {dossier.sha256}</p>
            ) : null}
            <Button
              type="button"
              variant="primary"
              loading={downloading}
              onClick={handleDownload}
            >
              Baixar dossiê
            </Button>
          </div>
        ) : state === 'failed' ? (
          <Alert tone="error" title="Falha na geração">
            A geração do dossiê falhou. Tente novamente em instantes.
          </Alert>
        ) : null}
      </div>
    </Card>
  );
}
