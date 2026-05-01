import type { ReactNode } from 'react';

import './components.css';

export interface FormFieldProps {
  label: string;
  htmlFor: string;
  error?: string;
  helperText?: string;
  children: ReactNode;
}

export function FormField({
  label,
  htmlFor,
  error,
  helperText,
  children,
}: FormFieldProps) {
  const helperId = helperText ? `${htmlFor}-helper` : undefined;
  const errorId = error ? `${htmlFor}-error` : undefined;

  return (
    <div className="ds-form-field">
      <label className="ds-form-field__label" htmlFor={htmlFor}>
        {label}
      </label>
      {children}
      {error ? (
        <span id={errorId} role="alert" className="ds-form-field__error">
          {error}
        </span>
      ) : helperText ? (
        <span id={helperId} className="ds-form-field__helper">
          {helperText}
        </span>
      ) : null}
    </div>
  );
}
