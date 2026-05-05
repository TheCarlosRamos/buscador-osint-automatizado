// TODO(issue-#176): replace stub with the investigator searches list +
// filters once GET /api/searches lands. The route is wired today so the
// sidebar can link to a real destination per #95.
export function MinhasBuscasPage() {
  return (
    <section className="app-stub-page" aria-labelledby="minhas-buscas-heading">
      <h1 id="minhas-buscas-heading" className="app-stub-page__title">
        Minhas Buscas
      </h1>
      <p className="app-stub-page__hint">
        Em breve: lista das suas buscas. Acompanhamento em{' '}
        <a
          href="https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/176"
          rel="noreferrer"
          target="_blank"
        >
          issue #176
        </a>
        .
      </p>
    </section>
  );
}
