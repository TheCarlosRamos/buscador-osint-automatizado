import { Component, type ReactNode } from 'react';

import { Alert, Button } from '../design-system/components';

/**
 * Issue #14 AC — global error boundary that catches *render* errors
 * thrown from any child route. Falls back to a friendly Alert + a
 * "Recarregar" button so the user has an out instead of a blank screen.
 *
 * The codebase keeps API-error handling per-page (see ``MinhasBuscasPage``,
 * ``DossiersListPage``) — that pattern is unaffected. This boundary only
 * fires when something *renders* incorrectly (null deref in a child,
 * thrown promise during render, etc.).
 */

interface ErrorBoundaryProps {
  children: ReactNode;
  /** Optional fallback override for tests. */
  fallback?: (error: Error, reset: () => void) => ReactNode;
}

interface ErrorBoundaryState {
  error: Error | null;
}

export class ErrorBoundary extends Component<
  ErrorBoundaryProps,
  ErrorBoundaryState
> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error): void {
    // Funnel through the browser console — the codebase doesn't ship a
    // generic frontend logger; the error is also surfaced visually.
    console.error('[ErrorBoundary] render error:', error);
  }

  reset = (): void => {
    this.setState({ error: null });
  };

  render(): ReactNode {
    const { error } = this.state;
    if (error === null) {
      return this.props.children;
    }
    if (this.props.fallback) {
      return this.props.fallback(error, this.reset);
    }
    return (
      <main
        style={{
          margin: '0 auto',
          maxWidth: 720,
          padding: 'var(--space-8) var(--space-6)',
        }}
      >
        <Alert tone="error" title="Algo deu errado">
          <p>Ocorreu um erro inesperado ao renderizar esta página.</p>
          <p style={{ marginTop: 'var(--space-3)' }}>
            <Button type="button" variant="primary" onClick={() => window.location.reload()}>
              Recarregar
            </Button>
          </p>
        </Alert>
      </main>
    );
  }
}
