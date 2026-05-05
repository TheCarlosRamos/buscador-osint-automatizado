// TODO(issue-#179): replace stub with the scrapers health dashboard
// once GET /api/scrapers/health lands. Route is gated by RoleGuard
// for ADMINISTRATOR.
export function ScrapersHealthPage() {
  return (
    <section
      className="app-stub-page"
      aria-labelledby="scrapers-health-heading"
    >
      <h1 id="scrapers-health-heading" className="app-stub-page__title">
        Saúde dos Scrapers
      </h1>
      <p className="app-stub-page__hint">
        Em breve: painel com status, latência e taxa de sucesso por scraper.
        Acompanhamento em{' '}
        <a
          href="https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/179"
          rel="noreferrer"
          target="_blank"
        >
          issue #179
        </a>
        .
      </p>
    </section>
  );
}
