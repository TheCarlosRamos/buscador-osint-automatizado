import { useState } from 'react';
import { useNavigate } from 'react-router-dom';

import { createSearch } from '../api/searches';
import { getSearchErrorMessage } from '../api/error-messages';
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
      // The form caller renders the alert above the inputs; we map the
      // backend error code to a specific Portuguese message (#374) so the
      // user sees *why* it failed (bad inquiry, bad CPF, rate limit, …)
      // instead of one generic "tente novamente". Issue #214 removed the
      // 404 path: the orchestrator creates the Inquiry row on first ref.
      setSubmitError(getSearchErrorMessage(error));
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
