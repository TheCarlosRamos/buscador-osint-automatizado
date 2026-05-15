import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import {
  getDossierById,
  getDossierDownloadUrl,
  getDossierStatusBySearchId,
  reviseDossier,
} from '../api/dossiers';
import {
  ApiError,
  DossierDownloadGoneError,
  DossierForbiddenError,
} from '../api/errors';
import { apiRuntime, readMockDownloadErrorFlag } from '../api/runtime';
import type { DossierDetail, SourceConsultStatus } from '../api/types';
import { Alert, Button, Card } from '../design-system/components';
import { useInactivityTimeout } from '../auth/use-inactivity-timeout';
import { PersonResultsList } from '../searches/components/PersonResultsList';
import {
  dossierStatusLabel,
  formatDateTimePt,
  sourceConsultLabel,
} from './dossier-present';
import './dossiers-pages.css';

const REVISION_STATUS_POLL_INTERVAL_MS = 2000;
const REVISION_STATUS_MAX_ATTEMPTS = 30;

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms);
  });
}

function triggerMockPdfDownload(detail: DossierDetail): void {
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

export function DossierDetailPage() {
  useInactivityTimeout();
  const params = useParams();
  const navigate = useNavigate();
  const dossierId = params.id?.trim() ?? '';
  const missingId = dossierId.length === 0;
  const [detail, setDetail] = useState<DossierDetail | null | undefined>(
    undefined,
  );
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [selectedEvidenceIds, setSelectedEvidenceIds] = useState<Set<string>>(
    () => new Set(),
  );
  const [selectedSourceIds, setSelectedSourceIds] = useState<Set<string>>(
    () => new Set(),
  );
  const [revisionJustification, setRevisionJustification] = useState('');
  const [revisionError, setRevisionError] = useState<string | null>(null);
  const [revisionNotice, setRevisionNotice] = useState<string | null>(null);
  const [revisionSubmitting, setRevisionSubmitting] = useState(false);

  async function handleDownloadVersionId(id: string): Promise<void> {
    setDownloadError(null);
    setDownloading(true);
    try {
      const { downloadUrl } = await getDossierDownloadUrl(id);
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
      setDownloading(false);
    }
  }

  async function handleDownloadClick(
    detailToDownload: DossierDetail,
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

    // Browser navigates to the presigned URL — bytes flow MinIO → browser
    // without crossing FastAPI (issue #154's "no PDF bytes through FastAPI"
    // AC). ``window.location.assign`` is preferred over a synthetic anchor
    // because the URL is fully signed; the browser's native handling
    // respects ``Content-Disposition: attachment`` from MinIO.
    await handleDownloadVersionId(detailToDownload.id);
  }

  function toggleSetValue(
    current: Set<string>,
    value: string,
    setter: (next: Set<string>) => void,
  ): void {
    const next = new Set(current);
    if (next.has(value)) {
      next.delete(value);
    } else {
      next.add(value);
    }
    setter(next);
  }

  async function handleRevisionSubmit(detailToRevise: DossierDetail) {
    setRevisionError(null);
    setRevisionNotice(null);
    const justification = revisionJustification.trim();
    if (!justification) {
      setRevisionError('Informe uma justificativa técnica para a revisão.');
      return;
    }
    if (selectedEvidenceIds.size === 0 && selectedSourceIds.size === 0) {
      setRevisionError(
        'Selecione ao menos uma evidência ou fonte para omitir.',
      );
      return;
    }

    setRevisionSubmitting(true);
    try {
      const accepted = await reviseDossier({
        dossierId: detailToRevise.id,
        justification,
        omittedEvidenceIds: [...selectedEvidenceIds].map(Number),
        omittedCollectionResultIds: [...selectedSourceIds].map(Number),
      });
      setRevisionNotice(
        'Revisão solicitada. Aguardando finalização da nova versão...',
      );
      setRevisionJustification('');
      setSelectedEvidenceIds(new Set());
      setSelectedSourceIds(new Set());

      for (
        let attempt = 0;
        attempt < REVISION_STATUS_MAX_ATTEMPTS;
        attempt += 1
      ) {
        const status = await getDossierStatusBySearchId(accepted.searchId);
        if (status.state === 'final' && status.dossierId !== null) {
          const nextDossierId = String(status.dossierId);
          const nextDetail = await getDossierById(nextDossierId);
          if (nextDetail !== null) {
            setDetail(nextDetail);
            setRevisionNotice('Nova versão finalizada e carregada.');
            if (nextDossierId !== detailToRevise.id) {
              navigate(`/dossiers/${nextDossierId}`, { replace: true });
            }
          }
          return;
        }
        if (status.state === 'revoked') {
          throw new Error('revision_revoked');
        }
        await wait(REVISION_STATUS_POLL_INTERVAL_MS);
      }

      setRevisionNotice(
        'Revisão solicitada. A geração ainda está em andamento; atualize a página em instantes.',
      );
    } catch {
      setRevisionError(
        'Não foi possível concluir a revisão. Verifique se este dossiê é a versão final mais recente e tente novamente.',
      );
    } finally {
      setRevisionSubmitting(false);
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

  const loading = !missingId && detail === undefined;
  const resolvedDetail = missingId ? null : detail;
  const canRequestRevision =
    resolvedDetail?.isLatestVersion === true &&
    resolvedDetail.status === 'completed';

  return (
    <main className="dossiers-shell">
      <nav className="dossiers-nav" aria-label="Navegacao do dossier">
        <div className="dossiers-nav__brand">
          <p className="dossiers-nav__eyebrow">PCDF · OSINT · RF05</p>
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
                    {!resolvedDetail.isLatestVersion ? (
                      <span className="dossiers-version-tag">
                        Versão antiga/substituída
                      </span>
                    ) : null}
                  </dd>
                </div>
                <div>
                  <dt>Versão</dt>
                  <dd>V{resolvedDetail.versionNumber}</dd>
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
              <Button
                type="button"
                variant="gold"
                onClick={() => void handleDownloadClick(resolvedDetail)}
                disabled={downloading}
              >
                {downloading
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
            </div>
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
                  {canRequestRevision ? (
                    <label className="dossiers-review-option">
                      <input
                        type="checkbox"
                        checked={selectedEvidenceIds.has(item.id)}
                        onChange={() =>
                          toggleSetValue(
                            selectedEvidenceIds,
                            item.id,
                            setSelectedEvidenceIds,
                          )
                        }
                      />
                      Omitir na nova versão
                    </label>
                  ) : null}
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
                  {canRequestRevision ? (
                    <label className="dossiers-review-option">
                      <input
                        type="checkbox"
                        checked={selectedSourceIds.has(source.id)}
                        onChange={() =>
                          toggleSetValue(
                            selectedSourceIds,
                            source.id,
                            setSelectedSourceIds,
                          )
                        }
                      />
                      Omitir resultado de coleta na nova versão
                    </label>
                  ) : null}
                  {source.detail ? (
                    <p className="dossiers-source-detail">{source.detail}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          </Card>

          {canRequestRevision ? (
            <Card>
              <h2 className="dossiers-empty__title">Revisão do dossiê</h2>
              <p className="dossiers-empty__body">
                Selecione itens acima para omitir apenas na nova versão do PDF.
                A versão atual permanece preservada para auditoria.
              </p>
              <label
                className="dossiers-review-label"
                htmlFor="revision-justification"
              >
                Justificativa técnica
              </label>
              <textarea
                id="revision-justification"
                className="dossiers-review-textarea"
                value={revisionJustification}
                onChange={(event) =>
                  setRevisionJustification(event.target.value)
                }
                rows={4}
              />
              <div className="dossiers-card-actions">
                <Button
                  type="button"
                  variant="gold"
                  onClick={() => void handleRevisionSubmit(resolvedDetail)}
                  disabled={revisionSubmitting}
                >
                  {revisionSubmitting
                    ? 'Solicitando...'
                    : `Gerar Versão ${resolvedDetail.versionNumber + 1}`}
                </Button>
              </div>
              {revisionError ? (
                <Alert tone="error" title="Revisão não solicitada">
                  {revisionError}
                </Alert>
              ) : null}
              {revisionNotice ? (
                <Alert tone="success" title="Revisão solicitada">
                  {revisionNotice}
                </Alert>
              ) : null}
            </Card>
          ) : resolvedDetail.isLatestVersion ? (
            <Card>
              <h2 className="dossiers-empty__title">Revisão do dossiê</h2>
              <p className="dossiers-empty__body">
                A revisão fica disponível após a finalização do PDF oficial.
                Aguarde a geração terminar antes de solicitar uma nova versão.
              </p>
            </Card>
          ) : null}

          <Card>
            <h2 className="dossiers-empty__title">Histórico forense</h2>
            <ul className="dossiers-sources-list">
              {resolvedDetail.versions.map((version) => (
                <li key={version.id}>
                  <div className="dossiers-source-head">
                    <p className="dossiers-source-name">
                      V{version.versionNumber}
                      {version.isLatestVersion
                        ? ' · atual'
                        : ' · antiga/substituída'}
                    </p>
                    <div className="dossiers-nav__actions">
                      <Link
                        className="dossiers-nav__link"
                        to={`/dossiers/${version.id}`}
                      >
                        Abrir
                      </Link>
                      <Button
                        type="button"
                        variant="secondary"
                        onClick={() => void handleDownloadVersionId(version.id)}
                        disabled={downloading}
                      >
                        Baixar versão
                      </Button>
                    </div>
                  </div>
                  <p className="dossiers-hash dossiers-table__mono">
                    {version.sha256}
                  </p>
                </li>
              ))}
            </ul>
          </Card>
        </>
      ) : null}
    </main>
  );
}
