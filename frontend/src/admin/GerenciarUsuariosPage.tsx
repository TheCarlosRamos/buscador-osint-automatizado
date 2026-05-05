// TODO(issue-#178): replace stub with the admin user management page
// once GET /api/auth/admin/users lands. Route is gated by RoleGuard
// for ADMINISTRATOR.
export function GerenciarUsuariosPage() {
  return (
    <section
      className="app-stub-page"
      aria-labelledby="gerenciar-usuarios-heading"
    >
      <h1 id="gerenciar-usuarios-heading" className="app-stub-page__title">
        Gerenciar Usuários
      </h1>
      <p className="app-stub-page__hint">
        Em breve: lista, criação e ações administrativas sobre usuários.
        Acompanhamento em{' '}
        <a
          href="https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/178"
          rel="noreferrer"
          target="_blank"
        >
          issue #178
        </a>
        .
      </p>
    </section>
  );
}
