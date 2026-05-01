import type { HTMLAttributes, ReactNode } from 'react';

import './components.css';

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  elevated?: boolean;
  children: ReactNode;
}

export function Card({ elevated, className, children, ...rest }: CardProps) {
  const classes = [
    'ds-card',
    elevated ? 'ds-card--elevated' : null,
    className,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <div className={classes} {...rest}>
      {children}
    </div>
  );
}
