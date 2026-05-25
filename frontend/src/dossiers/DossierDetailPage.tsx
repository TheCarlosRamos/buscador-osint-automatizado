import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';

import {
  getDossierById,
  getDossierDownloadUrl,
  getDossierVersionHistory,
  reviseDossier,
} from '../api/dossiers';
import {
  ApiError,
  DossierDownloadGoneError,
  DossierForbiddenError,
} from '../api/errors';
import { apiRuntime, readMockDownloadErrorFlag } from '../api/runtime';
import type {
  DossierDetail,
  DossierRevisionAcceptedResponse,
  DossierVersionHistoryItem,
  SourceConsultStatus,
} from '../api/types';
import { Alert, Button, Card } from '../design-system/components';
import { useInactivityTimeout } from '../auth/use-inactivity-timeout';
import { PersonResultsList } from '../searches/components/PersonResultsList';
import {
  dossierStatusLabel,
  formatDateTimePt,
  sourceConsultLabel,
} from './dossier-present';
import {
  DossierRevisionModal,
  type ConfirmDossierRevisionPayload,
} from './DossierRevisionModal';
import './dossiers-pages.css';

function triggerMockPdfDownload(
  detail: Pick<DossierDetail, 'id' | 'inquiryNumber' | 'createdAt'>,
): void {
  const lines = [
    '%PDF-1.4 mock',
    '',
    'Dossier simulado para desenvolvimento local.',
    `Identificador interno: ${detail.id}`,
    `Inquerito: ${detail.inquiryNumber}`,
    `Gerado em: ${detail.createdAt}`,
    '',
    'Substitua este arquivo pelo PDF oficial quando o pipeline de geracao estiver integrado ao MinIO.',
  ];
  const blob = new Blob([lines.join('\n')], {
    type: 'application/pdf',
  });
  const safeInquiry = detail.inquiryNumber.replace(/[^\w.-]+/g, '_');
  const filename = `dossier-${safeInquiry}.pdf`;
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = 'noopener';
  anchor.click();
  // Defer revocation: some browsers tear the blob URL down before the download
  // navigation initiates if we revoke synchronously after click().
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

function statusBadgeClass(status: DossierDetail['status']): string {
  switch (status) {
    case 'completed':
      return 'dossiers-status dossiers-status--completed';
    case 'in_progress':
      return 'dossiers-status dossiers-status--in_progress';
    case 'failed':
      return 'dossiers-status dossiers-status--failed';
    default: {
      const exhaustive: never = status;
      return exhaustive;
    }
  }
}

function sourceChipClass(status: SourceConsultStatus): string {
  switch (status) {
    case 'success':
      return 'dossiers-chip dossiers-chip--success';
    case 'failed':
      return 'dossiers-chip dossiers-chip--failed';
    case 'skipped':
      return 'dossiers-chip dossiers-chip--skipped';
    case 'pending':
      return 'dossiers-chip dossiers-chip--pending';
    default: {
      const exhaustive: never = status;
      return exhaustive;
    }
  }
}

function versionBadgeClass(item: DossierVersionHistoryItem): string {
  return item.isLatestVersion
    ? 'dossiers-version-badge dossiers-version-badge--latest'
    : 'dossiers-version-badge dossiers-version-badge--superseded';
}

function versionBadgeLabel(item: DossierVersionHistoryItem): string {
  return item.isLatestVersion ? 'Versao Atual' : 'Versao Substituida / Antiga';
}

export function DossierDetailPage() {
  useInactivityTimeout();
  const params = useParams();
  const dossierId = params.id?.trim() ?? '';
  const missingId = dossierId.length === 0;
  const [detail, setDetail] = useState<DossierDetail | null | undefined>(
    undefined,
  );
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloadingDossierId, setDownloadingDossierId] = useState<string | null>(
    null,
  );
  const [versionHistory, setVersionHistory] = useState<
    DossierVersionHistoryItem[]
  >([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [revisionOpen, setRevisionOpen] = useState(false);
  const [revisionSubmitting, setRevisionSubmitting] = useState(false);
  const [revisionError, setRevisionError] = useState<string | null>(null);
  const [revisionSuccess, setRevisionSuccess] =
    useState<DossierRevisionAcceptedResponse | null>(null);

  async function handleDownloadClick(
    dossierIdToDownload: string,
    detailToDownload: Pick<DossierDetail, 'id' | 'inquiryNumber' | 'createdAt'>,
  ): Promise<void> {
    // Mock branch: keep the in-browser blob behaviour from PR #117 so
    // offline dev still works without a real backend / MinIO. When the
    // ``?downloadError=forbidden|gone`` flag is set (issue #15 visual
    // regression), fall through to the real-flow code so the alert UX
    // renders exactly the way it does in production.
    if (apiRuntime.useMockApi && readMockDownloadErrorFlag() === null) {
      triggerMockPdfDownload(detailToDownload);
      return;
    }

    setDownloadError(null);
    setDownloadingDossierId(dossierIdToDownload);
    try {
      const { downloadUrl } = await getDossierDownloadUrl(dossierIdToDownload);
      // Browser navigates to the presigned URL — bytes flow MinIO → browser
      // without crossing FastAPI (issue #154's "no PDF bytes through FastAPI"
      // AC). ``window.location.assign`` is preferred over a synthetic anchor
      // because the URL is fully signed; the browser's native handling
      // respects ``Content-Disposition: attachment`` from MinIO.
      window.location.assign(downloadUrl);
    } catch (caught) {
      if (caught instanceof DossierDownloadGoneError) {
        setDownloadError(
          'O PDF deste dossiê não está mais disponível. Solicite uma nova geração.',
        );
      } else if (caught instanceof DossierForbiddenError) {
        setDownloadError('Você não tem permissão para baixar este dossiê.');
      } else if (caught instanceof ApiError && caught.status === 404) {
        setDownloadError('Dossiê não encontrado para download.');
      } else {
        setDownloadError(
          'Não foi possível gerar o link de download. Tente novamente em instantes.',
        );
      }
    } finally {
      setDownloadingDossierId(null);
    }
  }

  useEffect(() => {
    if (missingId) {
      return;
    }

    let cancelled = false;

    void (async () => {
      setError(null);
      setForbidden(false);
      setDetail(undefined);
      try {
        const next = await getDossierById(dossierId);
        if (!cancelled) {
          setDetail(next);
        }
      } catch (caught) {
        if (cancelled) {
          return;
        }
        // Issue #155: 403 (RBAC denial) renders a dedicated message,
        // distinct from the generic "não encontrado" empty state used
        // for 404 (where ``getDossierById`` resolves to ``null``).
        if (caught instanceof DossierForbiddenError) {
          setForbidden(true);
          setDetail(null);
          return;
        }
        setError(
          'Nao foi possivel carregar este dossier. Atualize a pagina ou volte para a lista.',
        );
        setDetail(null);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [dossierId, missingId]);

  useEffect(() => {
    if (!detail) {
      return;
    }

    let cancelled = false;
    void (async () => {
      setHistoryLoading(true);
      setHistoryError(null);
      try {
        const items = await getDossierVersionHistory(detail.searchId, detail);
        if (!cancelled) {
          setVersionHistory(items);
        }
      } catch {
        if (!cancelled) {
          setHistoryError(
            'Nao foi possivel carregar o historico de versoes.',
          );
          setVersionHistory([]);
        }
      } finally {
        if (!cancelled) {
          setHistoryLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [detail]);

  async function handleConfirmRevision(
    payload: ConfirmDossierRevisionPayload,
  ): Promise<void> {
    if (!detail) {
      return;
    }

    setRevisionSubmitting(true);
    setRevisionError(null);
    try {
      const accepted = await reviseDossier({
        searchId: detail.searchId,
        dossierId: detail.id,
        justification: payload.justification,
        excludedEvidenceIds: payload.excludedEvidenceIds,
        excludedResultIds: payload.excludedResultIds,
      });
      setRevisionSuccess(accepted);
      setRevisionOpen(false);
      const items = await getDossierVersionHistory(detail.searchId, detail);
      setVersionHistory(items);
    } catch {
      setRevisionError(
        'Nao foi possivel solicitar a revisao. Confira os itens e tente novamente.',
      );
    } finally {
      setRevisionSubmitting(false);
    }
  }

  const loading = !missingId && detail === undefined;
  const resolvedDetail = missingId ? null : detail;

  return (
    <main className="dossiers-shell">
      <nav className="dossiers-nav" aria-label="Navegacao do dossier">
        <div className="dossiers-nav__brand">
          <p className="dossiers-nav__eyebrow">Difraudes · CORF / PCDF</p>
          <h1 className="dossiers-nav__title">Detalhe do dossier</h1>
        </div>
        <div className="dossiers-nav__actions">
          <Link className="dossiers-nav__link" to="/dossiers">
            Voltar para lista
          </Link>
          <Link className="dossiers-nav__link" to="/">
            Painel inicial
          </Link>
        </div>
      </nav>

      {error ? (
        <Alert tone="error" title="Erro ao carregar">
          {error}
        </Alert>
      ) : null}

      {loading ? (
        <Card>
          <p className="dossiers-loading-line">Carregando dossier...</p>
        </Card>
      ) : null}

      {!loading && forbidden ? (
        <Card>
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">Acesso negado</h2>
            <p className="dossiers-empty__body">
              Você não tem permissão para visualizar este dossiê. Contate um
              supervisor caso acredite que isto é um erro.
            </p>
            <Link className="dossiers-nav__link" to="/dossiers">
              Voltar para lista de dossiês
            </Link>
          </div>
        </Card>
      ) : null}

      {!loading && resolvedDetail === null && error === null && !forbidden ? (
        <Card>
          <div className="dossiers-empty">
            <h2 className="dossiers-empty__title">Dossier nao encontrado</h2>
            <p className="dossiers-empty__body">
              Verifique se o identificador esta correto ou retorne para a lista
              para escolher outro registro.
            </p>
            <Link className="dossiers-nav__link" to="/dossiers">
              Ir para lista de dossiês
            </Link>
          </div>
        </Card>
      ) : null}

      {!loading && resolvedDetail ? (
        <>
          <Card>
            <div className="dossiers-detail-grid">
              <dl className="dossiers-meta-list">
                <div>
                  <dt>Criado em</dt>
                  <dd>{formatDateTimePt(resolvedDetail.createdAt)}</dd>
                </div>
                <div>
                  <dt>Inquerito</dt>
                  <dd className="dossiers-table__mono">
                    {resolvedDetail.inquiryNumber}
                  </dd>
                </div>
                <div>
                  <dt>Agente gerador</dt>
                  <dd>{resolvedDetail.createdByAgentName}</dd>
                </div>
                <div>
                  <dt>Status da geracao</dt>
                  <dd>
                    <span className={statusBadgeClass(resolvedDetail.status)}>
                      {dossierStatusLabel(resolvedDetail.status)}
                    </span>
                  </dd>
                </div>
                <div>
                  <dt>Versao</dt>
                  <dd>
                    <span
                      className={versionBadgeClass({
                        id: resolvedDetail.id,
                        searchId: resolvedDetail.searchId,
                        versionNumber: resolvedDetail.versionNumber ?? 1,
                        status: resolvedDetail.status,
                        isLatestVersion: resolvedDetail.isLatestVersion,
                        createdAt: resolvedDetail.createdAt,
                        createdByAgentName: resolvedDetail.createdByAgentName,
                        parentDossierId: resolvedDetail.parentDossierId,
                        omittedEvidenceCount: 0,
                        omittedResultCount: 0,
                      })}
                    >
                      {resolvedDetail.isLatestVersion
                        ? `Versao ${resolvedDetail.versionNumber ?? 1} Atual`
                        : `Versao ${resolvedDetail.versionNumber ?? 1} Substituida`}
                    </span>
                  </dd>
                </div>
              </dl>
              <div>
                <h2 className="dossiers-empty__title">Parametros da busca</h2>
                <ul className="dossiers-evidence-list">
                  {resolvedDetail.searchTerms.map((term, index) => (
                    <li
                      key={`${resolvedDetail.id}-search-term-${String(index)}`}
                    >
                      <span className="dossiers-chip">{term}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>

            <div className="dossiers-card-actions">
              {resolvedDetail.status === 'completed' &&
              resolvedDetail.isLatestVersion ? (
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => {
                    setRevisionError(null);
                    setRevisionOpen(true);
                  }}
                >
                  Revisar Dossie
                </Button>
              ) : null}
              <Button
                type="button"
                variant="gold"
                onClick={() =>
                  void handleDownloadClick(resolvedDetail.id, resolvedDetail)
                }
                disabled={downloadingDossierId === resolvedDetail.id}
              >
                {downloadingDossierId === resolvedDetail.id
                  ? 'Gerando link...'
                  : apiRuntime.useMockApi
                    ? 'Baixar PDF (mock)'
                    : 'Baixar PDF'}
              </Button>
              {downloadError ? (
                <Alert tone="error" title="Erro ao baixar">
                  {downloadError}
                </Alert>
              ) : null}
              {revisionSuccess ? (
                <Alert tone="success" title="Revisao solicitada">
                  Nova versao em processamento: {revisionSuccess.dossierId}.
                </Alert>
              ) : null}
            </div>
          </Card>

          <Card>
            <div className="dossiers-section-head">
              <div>
                <h2 className="dossiers-empty__title">
                  Historico de Versoes
                </h2>
                <p className="dossiers-empty__body">
                  Versoes substituidas continuam disponiveis para auditoria.
                </p>
              </div>
            </div>
            {historyLoading ? (
              <p className="dossiers-loading-line">Carregando historico...</p>
            ) : null}
            {historyError ? (
              <Alert tone="error" title="Historico indisponivel">
                {historyError}
              </Alert>
            ) : null}
            {!historyLoading && !historyError ? (
              <ol className="dossiers-version-list">
                {versionHistory.map((item) => (
                  <li key={item.id}>
                    <div className="dossiers-version-list__main">
                      <span className={versionBadgeClass(item)}>
                        {versionBadgeLabel(item)}
                      </span>
                      <div>
                        <p className="dossiers-source-name">
                          Versao {item.versionNumber}
                        </p>
                        <p className="dossiers-source-detail">
                          {formatDateTimePt(item.createdAt)}
                          {item.createdByAgentName
                            ? ` · ${item.createdByAgentName}`
                            : ''}
                        </p>
                        {item.revisionJustification ? (
                          <p className="dossiers-source-detail">
                            {item.revisionJustification}
                          </p>
                        ) : null}
                        {item.omittedEvidenceCount + item.omittedResultCount >
                        0 ? (
                          <p className="dossiers-source-detail">
                            {item.omittedEvidenceCount} evidencias e{' '}
                            {item.omittedResultCount} resultados omitidos
                          </p>
                        ) : null}
                      </div>
                    </div>
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      onClick={() =>
                        void handleDownloadClick(item.id, {
                          id: item.id,
                          inquiryNumber: resolvedDetail.inquiryNumber,
                          createdAt: item.createdAt,
                        })
                      }
                      disabled={downloadingDossierId === item.id}
                    >
                      {downloadingDossierId === item.id
                        ? 'Gerando link...'
                        : 'Baixar PDF'}
                    </Button>
                  </li>
                ))}
              </ol>
            ) : null}
          </Card>

          <Card>
            <h2 className="dossiers-empty__title">Evidencias e integridade</h2>
            <p className="dossiers-empty__body">
              Cada evidencia abaixo referencia o binario armazenado com hash
              SHA-256 para cadeia de custodia (CPP Art. 158-B — referencia
              arquitetural).
            </p>
            <ol className="dossiers-evidence-list">
              {resolvedDetail.evidenceItems.map((item, index) => (
                <li key={item.id}>
                  <p className="dossiers-source-name">
                    {index + 1}. {item.title}
                  </p>
                  <p className="dossiers-hash dossiers-table__mono">
                    {item.sha256}
                  </p>
                </li>
              ))}
            </ol>
          </Card>

          <PersonResultsList persons={resolvedDetail.persons} />

          <Card>
            <h2 className="dossiers-empty__title">Fontes consultadas</h2>
            <ul className="dossiers-sources-list">
              {resolvedDetail.sources.map((source) => (
                <li key={source.id}>
                  <div className="dossiers-source-head">
                    <p className="dossiers-source-name">{source.name}</p>
                    <span className={sourceChipClass(source.status)}>
                      {sourceConsultLabel(source.status)}
                    </span>
                  </div>
                  {source.detail ? (
                    <p className="dossiers-source-detail">{source.detail}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          </Card>
        </>
      ) : null}

      {revisionOpen && resolvedDetail ? (
        <DossierRevisionModal
          detail={resolvedDetail}
          submitting={revisionSubmitting}
          error={revisionError}
          onClose={() => setRevisionOpen(false)}
          onConfirm={handleConfirmRevision}
        />
      ) : null}
    </main>
  );
}
