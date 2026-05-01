import type { ReactNode } from 'react';

import './components.css';

export type AlertTone = 'success' | 'warning' | 'error' | 'info';

export interface AlertProps {
  tone: AlertTone;
  title?: string;
  children: ReactNode;
}

export function Alert({ tone, title, children }: AlertProps) {
  return (
    <div className={`ds-alert ds-alert--${tone}`} role="alert">
      {title ? <p className="ds-alert__title">{title}</p> : null}
      <div className="ds-alert__body">{children}</div>
    </div>
  );
}
