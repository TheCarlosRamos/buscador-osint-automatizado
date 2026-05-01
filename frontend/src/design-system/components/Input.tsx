import type { InputHTMLAttributes } from 'react';
import { forwardRef } from 'react';

import './components.css';

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  invalid?: boolean;
  mono?: boolean;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { invalid, mono, className, ...rest },
  ref,
) {
  const classes = [
    'ds-input',
    mono ? 'ds-input--mono' : null,
    invalid ? 'ds-input--invalid' : null,
    className,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <input
      ref={ref}
      className={classes}
      aria-invalid={invalid || undefined}
      {...rest}
    />
  );
});
