// TODO(issue-#177): replace stub with the audit log viewer once GET
// /api/audit-logs lands. Route is gated by RoleGuard for SUPERVISOR+.
export function AuditLogPage() {
  return (
    <section className="app-stub-page" aria-labelledby="audit-log-heading">
      <h1 id="audit-log-heading" className="app-stub-page__title">
        Audit Log
      </h1>
      <p className="app-stub-page__hint">
        Em breve: trilha de auditoria com filtros por ação, usuário e período.
        Acompanhamento em{' '}
        <a
          href="https://github.com/FCTE-UNB-EPS5/buscador-osint-automatizado-eps_2026_1_grupo_1/issues/177"
          rel="noreferrer"
          target="_blank"
        >
          issue #177
        </a>
        .
      </p>
    </section>
  );
}
