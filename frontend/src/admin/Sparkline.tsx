import { useId } from 'react';

export interface SparklineProps {
  values: (number | null)[];
  width?: number;
  height?: number;
  ariaLabel: string;
  /**
   * Min/max for the y-axis. When omitted, the range auto-fits the data
   * (with a 5% headroom). Pass an explicit range when the metric has a
   * meaningful domain (e.g. `[0, 1]` for a success rate) so a chart with
   * all values clustered near 0.95 doesn't get stretched to fill the box.
   */
  yRange?: [number, number];
}

/**
 * Tiny inline-SVG line chart. No axes, no tooltips — true sparkline.
 *
 * `values` is in chronological order (left → right). Nulls are gaps:
 * the polyline is split into segments so a missing sample doesn't draw
 * a misleading straight line across the gap. The accessible name is
 * required because a sparkline with no axis labels is opaque to a
 * screen-reader user.
 */
export function Sparkline({
  values,
  width = 240,
  height = 48,
  ariaLabel,
  yRange,
}: SparklineProps) {
  const id = useId();
  const padding = 2;
  const numeric = values.filter((v): v is number => v !== null);

  if (numeric.length === 0) {
    return (
      <svg
        className="sparkline sparkline--empty"
        width={width}
        height={height}
        role="img"
        aria-label={ariaLabel}
      >
        <text
          x={width / 2}
          y={height / 2}
          textAnchor="middle"
          dominantBaseline="middle"
          className="sparkline__empty-label"
        >
          —
        </text>
      </svg>
    );
  }

  const [minY, maxY] = yRange ?? [Math.min(...numeric), Math.max(...numeric)];
  const range = maxY - minY || 1;
  const stepX = values.length > 1 ? (width - 2 * padding) / (values.length - 1) : 0;

  const segments: string[] = [];
  let current: string[] = [];
  values.forEach((v, i) => {
    if (v === null) {
      if (current.length > 1) segments.push(current.join(' '));
      current = [];
      return;
    }
    const x = padding + i * stepX;
    const y = height - padding - ((v - minY) / range) * (height - 2 * padding);
    current.push(`${x.toFixed(2)},${y.toFixed(2)}`);
  });
  if (current.length > 1) segments.push(current.join(' '));

  return (
    <svg
      className="sparkline"
      width={width}
      height={height}
      role="img"
      aria-labelledby={id}
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
    >
      <title id={id}>{ariaLabel}</title>
      {segments.map((points, idx) => (
        <polyline
          key={idx}
          className="sparkline__line"
          fill="none"
          points={points}
        />
      ))}
    </svg>
  );
}
