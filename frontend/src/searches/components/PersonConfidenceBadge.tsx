import '../searches-pages.css';

/**
 * Issue #56 — confidence-score badge rendered on each
 * :func:`PersonResultsList` card.
 *
 * Bands (single source of truth, frontend-only). The thresholds were
 * picked against the ETL scoring breakdown documented in
 * ``backend/src/etl/confidence.py``: a fully-filled-out person from a
 * heavyweight source lands at ≥0.85, partial profiles cluster around
 * 0.5, and merge-bumps rarely cross 0.7 from a low base.
 *
 * | Range       | Tone   | Reused class                       |
 * | ----------- | ------ | ---------------------------------- |
 * | ≥ 0.70      | green  | ``dossiers-status--completed``     |
 * | 0.40 – 0.69 | amber  | ``dossiers-status--in_progress``   |
 * | < 0.40      | red    | ``dossiers-status--failed``        |
 */

export interface PersonConfidenceBadgeProps {
  score: number;
}

type Tone = 'high' | 'medium' | 'low';

function classifyTone(score: number): Tone {
  if (score >= 0.7) {
    return 'high';
  }
  if (score >= 0.4) {
    return 'medium';
  }
  return 'low';
}

const TONE_TO_PALETTE_CLASS: Record<Tone, string> = {
  high: 'dossiers-status dossiers-status--completed',
  medium: 'dossiers-status dossiers-status--in_progress',
  low: 'dossiers-status dossiers-status--failed',
};

const TONE_TO_LABEL: Record<Tone, string> = {
  high: 'alta',
  medium: 'média',
  low: 'baixa',
};

export function PersonConfidenceBadge({ score }: PersonConfidenceBadgeProps) {
  const tone = classifyTone(score);
  // Two-decimal display for compactness; the source data is stored at
  // 0.001 resolution but the extra digit is noise on a glance-bar.
  const text = score.toFixed(2);
  const a11y = `Confiança ${TONE_TO_LABEL[tone]}: ${text}`;
  return (
    <span className={`confidence-badge ${TONE_TO_PALETTE_CLASS[tone]}`} aria-label={a11y}>
      {text}
    </span>
  );
}
