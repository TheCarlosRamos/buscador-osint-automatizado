import { useState } from 'react';
import { useNavigate } from 'react-router-dom';

import { createSearch } from '../api/searches';
import { ApiError } from '../api/errors';
import type { CreateSearchRequest } from '../api/types';

import { SearchForm } from './components/SearchForm';

/**
 * Issues #14 / #63 / #64 — entry point for the investigator workflow.
 *
 * Wraps :func:`SearchForm` with the API call and navigation. On 202 the
 * page hands off to ``/searches/:searchId`` so the progress + dossier
 * flow can take over. The page itself is intentionally thin so the form
 * is unit-testable in isolation.
 */
export function NewSearchPage() {
  const navigate = useNavigate();
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  async function handleSubmit(payload: CreateSearchRequest): Promise<void> {
    setSubmitting(true);
    setSubmitError(null);
    try {
      const accepted = await createSearch(payload);
      navigate(`/searches/${accepted.searchId}`, {
        state: { fromNewSearch: true, inquiryNumber: payload.inquiryNumber },
      });
    } catch (error) {
      // The form caller renders the alert above the inputs; we only
      // pick a friendly Portuguese message based on the typed error.
      const message =
        error instanceof ApiError && error.status === 422
          ? 'Algum campo é inválido. Revise e tente novamente.'
          : error instanceof ApiError && error.status === 404
            ? 'Inquérito não encontrado. Confira o número informado.'
            : error instanceof ApiError && error.status === 429
              ? 'Você atingiu o limite de buscas simultâneas. Aguarde uma concluir.'
              : 'Não foi possível iniciar a busca. Tente novamente em instantes.';
      setSubmitError(message);
      setSubmitting(false);
    }
  }

  function handleCancel() {
    navigate('/searches');
  }

  return (
    <main className="dossiers-shell">
      <SearchForm
        onSubmit={handleSubmit}
        onCancel={handleCancel}
        submitting={submitting}
        submitError={submitError}
      />
    </main>
  );
}
