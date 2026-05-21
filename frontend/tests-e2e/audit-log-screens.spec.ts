import { expect, test, type Page } from '@playwright/test';

/**
 * Issue #177 — visual regression baselines for the Trilha de Auditoria
 * page (``/audit-log``).
 *
 * Same boot mode as :file:`dossiers-screens.spec.ts` (#15) — production
 * Vite preview in mock mode. The mock branch of
 * ``frontend/src/api/audit.ts`` honours the login e-mail to pick a role
 * and applies the same RBAC rule the real backend applies for
 * ``GET /api/audit-logs``.
 *
 * Coverage:
 *   - List default (administrator sees the full mock catalogue, mix
 *     of user-attributed and system rows)
 *   - List filtered by ``action=dossier.create``
 *   - List filtered with no matching results
 *   - List with one row's details panel expanded (collapsible row +
 *     immutability badge in view together)
 *   - Investigator deep-link redirected by RoleGuard (lands at /, not
 *     the audit page — proof the guard fires; the screenshot of the
 *     dashboard acts as the regression guard)
 */

const ADMIN_EMAIL = 'admin@pcdf.example.com';
const INVESTIGATOR_EMAIL = 'investigator@pcdf.example.com';
const SUPERVISOR_EMAIL = 'supervisor@pcdf.example.com';

async function loginAndGoTo(
  page: Page,
  email: string,
  targetPath: string,
): Promise<void> {
  await page.goto(targetPath);
  await page.getByLabel('E-mail').fill(email);
  await page.getByLabel('Senha').fill('any-password');
  await page.getByRole('button', { name: 'Entrar' }).click();
}

test.describe('Audit log viewer', () => {
  test('renders the default populated trail for the administrator', async ({
    page,
  }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/audit-log');

    await expect(
      page.getByRole('heading', { name: 'Trilha de auditoria' }),
    ).toBeVisible();
    await expect(page.getByText('dossier.create').first()).toBeVisible();
    await expect(page.getByText('etl.start')).toBeVisible();
    // Immutability badge appears on every visible row, now with hash chain reference.
    expect(await page.getByText('Estruturalmente imutável').count()).toBeGreaterThan(0);
    expect(await page.getByText(/^Hash: /).count()).toBeGreaterThan(0);

    await expect(page).toHaveScreenshot('audit-log-default.png', {
      fullPage: true,
    });
  });

  test('renders the trail filtered by action=dossier.create', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/audit-log');
    await expect(page.getByText('dossier.create').first()).toBeVisible();

    // Locate the Ação input by id — getByLabel('Ação') is unreliable
    // when "Ação" also appears as a column header on the same page.
    await page.locator('#filter-audit-action').fill('dossier.create');
    await page.getByRole('button', { name: 'Aplicar filtros' }).click();

    await expect(page.getByText(/Mostrando 1 de 1 registros/)).toBeVisible();
    // The system row should be filtered out.
    await expect(page.getByText('etl.start')).toHaveCount(0);

    await expect(page).toHaveScreenshot('audit-log-filtered-action.png', {
      fullPage: true,
    });
  });

  test('renders the no-results-for-filters empty state', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/audit-log');
    await expect(page.getByText('dossier.create').first()).toBeVisible();

    await page.locator('#filter-audit-action').fill('___NO_MATCH_ACTION___');
    await page.getByRole('button', { name: 'Aplicar filtros' }).click();

    await expect(
      page.getByText('Nenhum resultado para os filtros'),
    ).toBeVisible();

    await expect(page).toHaveScreenshot('audit-log-no-results.png', {
      fullPage: true,
    });
  });

  test('renders the expanded details row when "Detalhes" is clicked', async ({
    page,
  }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/audit-log');
    await expect(page.getByText('dossier.create').first()).toBeVisible();

    await page.getByRole('button', { name: 'Detalhes' }).first().click();

    // The details row exposes the actor + payload pretty-printed JSON.
    await expect(page.getByText('Actor').first()).toBeVisible();
    await expect(page.getByText('Payload').first()).toBeVisible();

    await expect(page).toHaveScreenshot('audit-log-details-expanded.png', {
      fullPage: true,
    });
  });

  test('renders the supervisor view (same simplification as dossier mock)', async ({
    page,
  }) => {
    await loginAndGoTo(page, SUPERVISOR_EMAIL, '/audit-log');

    await expect(
      page.getByRole('heading', { name: 'Trilha de auditoria' }),
    ).toBeVisible();
    await expect(page.getByText('dossier.create').first()).toBeVisible();

    await expect(page).toHaveScreenshot('audit-log-supervisor-view.png', {
      fullPage: true,
    });
  });

  test('redirects an investigator who deep-links to /audit-log', async ({
    page,
  }) => {
    await loginAndGoTo(page, INVESTIGATOR_EMAIL, '/audit-log');

    // RoleGuard catches the unauthorised role and bounces to /. The
    // dashboard heading is the regression guard for the redirect.
    await expect(
      page.getByRole('heading', { name: /buscador|dashboard|painel/i }),
    ).toBeVisible({ timeout: 5000 });
    await expect(
      page.getByRole('heading', { name: 'Trilha de auditoria' }),
    ).toHaveCount(0);
  });
});
