import { render, screen } from '@testing-library/react';
import type { ReactElement } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ErrorBoundary } from './ErrorBoundary';

function ThrowingChild({ message }: { message: string }): ReactElement {
  throw new Error(message);
}

describe('ErrorBoundary', () => {
  let consoleSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    // Suppress the React-in-development re-throw noise — the boundary
    // already logs once via componentDidCatch.
    consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
  });
  afterEach(() => {
    consoleSpy.mockRestore();
  });

  it('renders the children when nothing throws', () => {
    render(
      <ErrorBoundary>
        <p>ok</p>
      </ErrorBoundary>,
    );
    expect(screen.getByText('ok')).toBeInTheDocument();
  });

  it('renders the fallback Alert when a child throws on render', () => {
    render(
      <ErrorBoundary>
        <ThrowingChild message="boom" />
      </ErrorBoundary>,
    );
    expect(screen.getByText(/Algo deu errado/i)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Recarregar/i }),
    ).toBeInTheDocument();
  });

  it('uses the fallback override when provided', () => {
    render(
      <ErrorBoundary
        fallback={(error) => <p data-testid="custom-fallback">{error.message}</p>}
      >
        <ThrowingChild message="custom" />
      </ErrorBoundary>,
    );
    expect(screen.getByTestId('custom-fallback')).toHaveTextContent('custom');
  });
});
