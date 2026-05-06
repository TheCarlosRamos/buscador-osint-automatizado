import { expect, test, type Page } from '@playwright/test';

/**
 * Issue #176 — visual regression baselines for the Minhas Buscas list.
 *
 * Mirrors :file:`dossiers-screens.spec.ts` (#15). Runs against the
 * production Vite preview in mock mode; the mock branches of
 * ``frontend/src/api/auth.ts`` + ``frontend/src/api/searches.ts`` honour
 * the login e-mail to pick a role and apply the same RBAC scope the
 * real backend applies for ``GET /api/searches``.
 *
 * Coverage:
 *   - List default (admin sees the full mock catalogue, mix of
 *     dossier-link / dash)
 *   - List filtered by status=completed
 *   - List with no results for the active filters
 *   - List investigator scope (only own rows)
 *   - List supervisor scope (full catalogue in mock — same simplification
 *     ``dossiers-screens.spec.ts`` makes; real backend applies team
 *     scope per #163)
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

test.describe('Minhas Buscas list', () => {
  test('renders the default populated list for the administrator', async ({
    page,
  }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/searches');

    await expect(
      page.getByRole('heading', { name: 'Minhas buscas' }),
    ).toBeVisible();
    await expect(page.getByText('PCDF/2026/INQ-1201')).toBeVisible();
    await expect(page.getByText('PCDF/2025/INQ-0902')).toBeVisible();
    await expect(page.getByText(/Mostrando 4 de 4 buscas/)).toBeVisible();
    // At least one row carries the dossier deep-link.
    await expect(
      page.getByRole('link', { name: 'Ver dossiê' }).first(),
    ).toBeVisible();

    await expect(page).toHaveScreenshot('searches-list-default.png', {
      fullPage: true,
    });
  });

  test('renders the catalog filtered by status=completed', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/searches');
    await expect(page.getByText('PCDF/2026/INQ-1201')).toBeVisible();

    await page.getByLabel('Status').selectOption('completed');
    await page.getByRole('button', { name: 'Aplicar filtros' }).click();

    // Only the one completed row remains (PCDF/2026/INQ-1201).
    await expect(page.getByText('PCDF/2026/INQ-1201')).toBeVisible();
    await expect(page.getByText(/Mostrando 1 de 1 buscas/)).toBeVisible();

    await expect(page).toHaveScreenshot(
      'searches-list-filtered-status-completed.png',
      { fullPage: true },
    );
  });

  test('renders the no-results-for-filters empty state', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/searches');
    await expect(page.getByText('PCDF/2026/INQ-1201')).toBeVisible();

    await page
      .getByLabel('Número do inquérito')
      .fill('___NO_MATCH_INQ___');
    await page.getByRole('button', { name: 'Aplicar filtros' }).click();

    await expect(
      page.getByText('Nenhum resultado para os filtros'),
    ).toBeVisible();

    await expect(page).toHaveScreenshot('searches-list-no-results.png', {
      fullPage: true,
    });
  });

  test('renders the investigator-scoped subset when logged in as investigator', async ({
    page,
  }) => {
    await loginAndGoTo(page, INVESTIGATOR_EMAIL, '/searches');

    // Investigator (id=2) owns rows 101 and 102 in the mock catalog.
    await expect(page.getByText('PCDF/2026/INQ-1201')).toBeVisible();
    await expect(page.getByText('PCDF/2026/INQ-1207')).toBeVisible();
    // Sanity: rows belonging to other roles are absent.
    await expect(page.getByText('PCDF/2026/INQ-1199')).toHaveCount(0);
    await expect(page.getByText('PCDF/2025/INQ-0902')).toHaveCount(0);
    await expect(page.getByText(/Mostrando 2 de 2 buscas/)).toBeVisible();

    await expect(page).toHaveScreenshot('searches-list-investigator-scope.png', {
      fullPage: true,
    });
  });

  test('renders the full catalog when logged in as supervisor', async ({
    page,
  }) => {
    await loginAndGoTo(page, SUPERVISOR_EMAIL, '/searches');

    // Supervisor in mock-mode sees the full catalogue (the real backend
    // applies team scope per #163; the mock takes the same simplification
    // as ``dossiers-screens.spec.ts``).
    await expect(page.getByText('PCDF/2026/INQ-1201')).toBeVisible();
    await expect(page.getByText(/Mostrando 4 de 4 buscas/)).toBeVisible();

    await expect(page).toHaveScreenshot('searches-list-supervisor-scope.png', {
      fullPage: true,
    });
  });
});
