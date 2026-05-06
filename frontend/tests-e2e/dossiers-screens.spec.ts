import { expect, test, type Page } from '@playwright/test';

/**
 * Issue #15 — visual regression baselines for the dossiers list and detail
 * screens.
 *
 * Run against the production Vite build in mock mode. The mock branches of
 * ``frontend/src/api/auth.ts`` + ``frontend/src/api/dossiers.ts`` honour the
 * login e-mail to pick a role (admin / supervisor / investigator) and apply
 * the same RBAC rule the real backend applies, so every visual scenario
 * below works without a backend running. PNG baselines live under
 * ``tests-e2e/__screenshots__/``.
 *
 * Regenerate after intentional UI changes:
 *   npm run test:e2e:update-snapshots
 *
 * Coverage:
 *   - List default (admin sees full catalogue)
 *   - List with status filter applied
 *   - List with no results for the active filters
 *   - List page 2 (pagination boundary)
 *   - List empty catalogue (?empty=1 mock flag)
 *   - List investigator scope (only own dossiers)
 *   - List supervisor scope (full catalogue, distinct from admin login state)
 *   - Detail completed
 *   - Detail not found (404 sentinel)
 *   - Detail download forbidden (403 alert via ?downloadError=forbidden)
 *   - Detail download gone (410 alert via ?downloadError=gone)
 */

const ADMIN_EMAIL = 'admin@pcdf.example.com';
const INVESTIGATOR_EMAIL = 'investigator@pcdf.example.com';
const SUPERVISOR_EMAIL = 'supervisor@pcdf.example.com';

/**
 * Deep-link to a protected route while unauthenticated. ProtectedRoute
 * redirects to /login carrying the original ``pathname+search`` in router
 * state; LoginPage navigates back to that URL on successful sign-in. This
 * is the production redirect-after-login flow — the test relies on it
 * rather than ``page.goto`` after login (auth tokens live only in React
 * memory, so a hard navigation would clear the session).
 */
async function loginAndGoTo(
  page: Page,
  email: string,
  targetPath: string,
): Promise<void> {
  await page.goto(targetPath);
  // Bounced to /login by ProtectedRoute.
  await page.getByLabel('E-mail').fill(email);
  await page.getByLabel('Senha').fill('any-password');
  await page.getByRole('button', { name: 'Entrar' }).click();
}

test.describe('Dossiers list', () => {
  test('renders the default populated list for the administrator', async ({
    page,
  }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/dossiers');

    await expect(
      page.getByRole('heading', { name: 'Dossiês gerados' }),
    ).toBeVisible();
    // First date-desc row of the 42-item catalog: dos-0001 / INQ-1200.
    await expect(page.getByText('PCDF/2026/INQ-1200')).toBeVisible();
    await expect(
      page.getByRole('button', { name: 'Aplicar filtros' }),
    ).toBeVisible();

    await expect(page).toHaveScreenshot('dossiers-list-default.png', {
      fullPage: true,
    });
  });

  test('renders the catalog filtered by status=completed', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/dossiers');
    await expect(page.getByText('PCDF/2026/INQ-1200')).toBeVisible();

    await page.getByLabel('Status').selectOption('completed');
    await page.getByRole('button', { name: 'Aplicar filtros' }).click();

    // Wait for the table to re-render with the filtered subset. Status
    // cycle starts at "completed" for i=0 so INQ-1200 stays visible.
    await expect(page.getByText('PCDF/2026/INQ-1200')).toBeVisible();

    await expect(page).toHaveScreenshot(
      'dossiers-list-filtered-status-completed.png',
      { fullPage: true },
    );
  });

  test('renders the no-results-for-filters empty state', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/dossiers');
    await expect(page.getByText('PCDF/2026/INQ-1200')).toBeVisible();

    await page.getByLabel('Numero do inquerito').fill('___NO_MATCH_INQ___');
    await page.getByRole('button', { name: 'Aplicar filtros' }).click();

    await expect(
      page.getByText('Nenhum resultado para os filtros'),
    ).toBeVisible();

    await expect(page).toHaveScreenshot('dossiers-list-no-results.png', {
      fullPage: true,
    });
  });

  test('renders page 2 of the paginated catalog', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/dossiers');
    await expect(page.getByText('PCDF/2026/INQ-1200')).toBeVisible();

    await page.getByRole('button', { name: 'Proxima' }).click();

    // Page 2 of 42 items @ 20/page starts at i=20 → INQ-1220.
    await expect(page.getByText('PCDF/2026/INQ-1220')).toBeVisible();
    // "Anterior" should now be enabled.
    await expect(page.getByRole('button', { name: 'Anterior' })).toBeEnabled();

    await expect(page).toHaveScreenshot('dossiers-list-page-2.png', {
      fullPage: true,
    });
  });

  test('renders the empty-catalog state when ?empty=1 is set', async ({
    page,
  }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/dossiers?empty=1');

    await expect(page.getByText('Ainda nao ha dossiês')).toBeVisible();

    await expect(page).toHaveScreenshot('dossiers-list-empty-catalog.png', {
      fullPage: true,
    });
  });

  test('renders the investigator-scoped subset when logged in as investigator', async ({
    page,
  }) => {
    await loginAndGoTo(page, INVESTIGATOR_EMAIL, '/dossiers');

    // Mock catalogue cycles owners 1,2,3. Investigator (id=2) owns indexes
    // 1, 4, 7, ... -> first row (date desc) is INQ-1201.
    await expect(page.getByText('PCDF/2026/INQ-1201')).toBeVisible();
    // Sanity: rows belonging to other roles are absent.
    await expect(page.getByText('PCDF/2026/INQ-1200')).toHaveCount(0);
    await expect(page.getByText('PCDF/2026/INQ-1202')).toHaveCount(0);
    // 14 of 42 records (42 / 3) belong to the investigator.
    await expect(page.getByText(/Mostrando 14 de 14 dossiês/)).toBeVisible();

    await expect(page).toHaveScreenshot(
      'dossiers-list-investigator-scope.png',
      {
        fullPage: true,
      },
    );
  });

  test('renders the full catalog when logged in as supervisor', async ({
    page,
  }) => {
    await loginAndGoTo(page, SUPERVISOR_EMAIL, '/dossiers');

    // Supervisor sees everything — mirror admin view in count, but the page
    // came in via a distinct identity so this acts as the regression guard
    // that mock-mode RBAC honours role and not just user-id.
    await expect(page.getByText('PCDF/2026/INQ-1200')).toBeVisible();
    await expect(page.getByText(/Mostrando 20 de 42 dossiês/)).toBeVisible();

    await expect(page).toHaveScreenshot('dossiers-list-supervisor-scope.png', {
      fullPage: true,
    });
  });
});

test.describe('Dossier detail', () => {
  test('renders the completed dossier detail with evidence + sources', async ({
    page,
  }) => {
    // dos-0001 is i=0, status=completed, owned by admin (id 1).
    await loginAndGoTo(page, ADMIN_EMAIL, '/dossiers/dos-0001');

    await expect(
      page.getByRole('heading', { name: 'Detalhe do dossier' }),
    ).toBeVisible();
    await expect(page.getByText('PCDF/2026/INQ-1200')).toBeVisible();
    await expect(
      page.getByRole('heading', { name: 'Evidencias e integridade' }),
    ).toBeVisible();
    await expect(
      page.getByRole('heading', { name: 'Fontes consultadas' }),
    ).toBeVisible();

    await expect(page).toHaveScreenshot('dossier-detail-completed.png', {
      fullPage: true,
    });
  });

  test('renders the "não encontrado" empty state for an unknown id', async ({
    page,
  }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/dossiers/dos-9999-missing');

    await expect(page.getByText('Dossier nao encontrado')).toBeVisible();

    await expect(page).toHaveScreenshot('dossier-detail-not-found.png', {
      fullPage: true,
    });
  });

  test('renders the 403 alert when ?downloadError=forbidden is set', async ({
    page,
  }) => {
    await loginAndGoTo(
      page,
      ADMIN_EMAIL,
      '/dossiers/dos-0001?downloadError=forbidden',
    );
    await expect(page.getByText('PCDF/2026/INQ-1200')).toBeVisible();

    await page.getByRole('button', { name: /Baixar PDF/i }).click();

    await expect(
      page.getByText(/permissão para baixar este dossiê/i),
    ).toBeVisible();

    await expect(page).toHaveScreenshot(
      'dossier-detail-download-forbidden.png',
      { fullPage: true },
    );
  });

  test('renders the 410 alert when ?downloadError=gone is set', async ({
    page,
  }) => {
    await loginAndGoTo(
      page,
      ADMIN_EMAIL,
      '/dossiers/dos-0001?downloadError=gone',
    );
    await expect(page.getByText('PCDF/2026/INQ-1200')).toBeVisible();

    await page.getByRole('button', { name: /Baixar PDF/i }).click();

    await expect(page.getByText(/não está mais disponível/i)).toBeVisible();

    await expect(page).toHaveScreenshot('dossier-detail-download-gone.png', {
      fullPage: true,
    });
  });
});
