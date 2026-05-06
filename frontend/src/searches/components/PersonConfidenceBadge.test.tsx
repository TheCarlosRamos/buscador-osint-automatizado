import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { PersonConfidenceBadge } from './PersonConfidenceBadge';

describe('PersonConfidenceBadge', () => {
  it('renders the green high-confidence band for scores ≥ 0.70', () => {
    const { container } = render(<PersonConfidenceBadge score={0.94} />);
    const span = container.querySelector('.confidence-badge')!;
    expect(span.className).toContain('dossiers-status--completed');
    expect(span.textContent).toBe('0.94');
  });

  it('renders the amber medium-confidence band for 0.40–0.69', () => {
    const { container } = render(<PersonConfidenceBadge score={0.55} />);
    const span = container.querySelector('.confidence-badge')!;
    expect(span.className).toContain('dossiers-status--in_progress');
    expect(span.textContent).toBe('0.55');
  });

  it('renders the red low-confidence band for scores < 0.40', () => {
    const { container } = render(<PersonConfidenceBadge score={0.18} />);
    const span = container.querySelector('.confidence-badge')!;
    expect(span.className).toContain('dossiers-status--failed');
    expect(span.textContent).toBe('0.18');
  });

  it('treats the threshold values as inclusive on the lower bound', () => {
    // 0.40 lands in medium, not low (boundary: ≥ 0.40 → medium).
    const { container, rerender } = render(<PersonConfidenceBadge score={0.4} />);
    expect(
      container.querySelector('.confidence-badge')!.className,
    ).toContain('dossiers-status--in_progress');

    // 0.70 lands in high, not medium (boundary: ≥ 0.70 → high).
    rerender(<PersonConfidenceBadge score={0.7} />);
    expect(
      container.querySelector('.confidence-badge')!.className,
    ).toContain('dossiers-status--completed');
  });

  it('exposes a Portuguese aria-label for screen readers', () => {
    render(<PersonConfidenceBadge score={0.82} />);
    expect(screen.getByLabelText(/Confiança alta: 0.82/i)).toBeInTheDocument();
  });
});
