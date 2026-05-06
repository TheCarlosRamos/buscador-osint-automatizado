/**
 * Sparkline (#189) — points-rendering and gap-handling contract.
 */

import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { Sparkline } from './Sparkline';

describe('Sparkline', () => {
  it('renders an empty placeholder when every value is null', () => {
    const { container } = render(
      <Sparkline values={[null, null, null]} ariaLabel="empty series" />,
    );
    expect(container.querySelector('.sparkline--empty')).toBeInTheDocument();
    expect(container.querySelector('polyline')).toBeNull();
  });

  it('draws one polyline through the points when values are continuous', () => {
    const { container } = render(
      <Sparkline
        values={[0, 0.5, 1]}
        width={100}
        height={50}
        yRange={[0, 1]}
        ariaLabel="continuous"
      />,
    );
    const polylines = container.querySelectorAll('polyline');
    expect(polylines).toHaveLength(1);
    const points = polylines[0].getAttribute('points');
    // 3 coordinate pairs.
    expect(points?.split(' ')).toHaveLength(3);
  });

  it('splits into separate segments around null gaps', () => {
    const { container } = render(
      <Sparkline
        values={[0, 0.5, null, 0.8, 1]}
        ariaLabel="with-gap"
        yRange={[0, 1]}
      />,
    );
    const polylines = container.querySelectorAll('polyline');
    // Two segments: [0, 0.5] before the gap, [0.8, 1] after.
    expect(polylines).toHaveLength(2);
  });

  it('skips a single-point segment (a polyline needs at least two points)', () => {
    const { container } = render(
      <Sparkline
        values={[0.3, null, null, 0.9, null, 0.1, 0.2]}
        ariaLabel="islands"
        yRange={[0, 1]}
      />,
    );
    // First and second data points are isolated (single-points), only the
    // [0.1, 0.2] tail forms a drawable segment.
    expect(container.querySelectorAll('polyline')).toHaveLength(1);
  });

  it('exposes the ariaLabel as an accessible name via <title>', () => {
    const { getByRole } = render(
      <Sparkline values={[1, 2, 3]} ariaLabel="taxa de sucesso" />,
    );
    expect(getByRole('img', { name: 'taxa de sucesso' })).toBeInTheDocument();
  });
});
