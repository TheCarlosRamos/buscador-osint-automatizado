import { expect, test, type Page } from '@playwright/test';

/**
 * Issue #178 — visual regression baselines for the Gerenciar Usuários
 * page (``/admin/users``).
 *
 * Same boot mode as :file:`dossiers-screens.spec.ts` (#15) — production
 * Vite preview in mock mode. The mock branch of
 * ``frontend/src/api/admin-users.ts`` keeps a single in-memory
 * catalogue across the test file; tests that mutate (create / status
 * change) run after the read-only ones so a baseline doesn't drift.
 *
 * Coverage:
 *   - List default (administrator view)
 *   - List filtered by status=active
 *   - List with no matching results for the filters
 *   - Create-user modal open
 *   - Status modal open (for the locked agent)
 *   - Reset-password modal open
 *   - Investigator deep-link redirected by RoleGuard (DOM only)
 */

const ADMIN_EMAIL = 'admin@pcdf.example.com';
const INVESTIGATOR_EMAIL = 'investigator@pcdf.example.com';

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

test.describe('Admin users page', () => {
  test('renders the default populated list for the administrator', async ({
    page,
  }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/admin/users');

    await expect(
      page.getByRole('heading', { name: 'Gerenciar usuários' }),
    ).toBeVisible();
    await expect(page.getByText('admin@pcdf.test')).toBeVisible();
    await expect(page.getByText('locked-agent@pcdf.test')).toBeVisible();
    // The locked agent shows an "Até ..." cell instead of "0 falhas".
    await expect(page.getByText(/Até /).first()).toBeVisible();

    await expect(page).toHaveScreenshot('admin-users-default.png', {
      fullPage: true,
    });
  });

  test('renders the list filtered by status=active', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/admin/users');
    await expect(page.getByText('admin@pcdf.test')).toBeVisible();

    await page.locator('#filter-admin-status').selectOption('active');
    await page.getByRole('button', { name: 'Aplicar filtros' }).click();

    // Inactive agent must drop out; locked-but-active agent stays.
    await expect(page.getByText('inactive-agent@pcdf.test')).toHaveCount(0);
    await expect(page.getByText('locked-agent@pcdf.test')).toBeVisible();

    await expect(page).toHaveScreenshot('admin-users-filtered-active.png', {
      fullPage: true,
    });
  });

  test('renders the no-results-for-filters empty state', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/admin/users');
    await expect(page.getByText('admin@pcdf.test')).toBeVisible();

    await page.locator('#filter-admin-email').fill('___NO_MATCH_EMAIL___');
    await page.getByRole('button', { name: 'Aplicar filtros' }).click();

    await expect(
      page.getByText('Nenhum resultado para os filtros'),
    ).toBeVisible();

    await expect(page).toHaveScreenshot('admin-users-no-results.png', {
      fullPage: true,
    });
  });

  test('opens the create-user modal', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/admin/users');
    await expect(page.getByText('admin@pcdf.test')).toBeVisible();

    await page.getByRole('button', { name: 'Criar usuário' }).click();

    await expect(
      page.getByRole('heading', { name: 'Criar usuário' }),
    ).toBeVisible();
    await expect(page.getByLabel('Senha inicial')).toBeVisible();

    await expect(page).toHaveScreenshot('admin-users-create-modal.png', {
      fullPage: true,
    });
  });

  test('opens the status modal for the locked agent', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/admin/users');
    await expect(page.getByText('locked-agent@pcdf.test')).toBeVisible();

    // The locked agent is the 5th row — pick the matching "Alterar
    // status" button via its row. Locator: row whose first cell text
    // contains the email, then the action button inside that row.
    const lockedRow = page.locator('tr', {
      has: page.getByText('locked-agent@pcdf.test'),
    });
    await lockedRow.getByRole('button', { name: 'Alterar status' }).click();

    await expect(
      page.getByRole('heading', { name: /Alterar status — locked-agent/ }),
    ).toBeVisible();

    await expect(page).toHaveScreenshot('admin-users-status-modal.png', {
      fullPage: true,
    });
  });

  test('opens the reset-password modal', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/admin/users');
    await expect(page.getByText('admin@pcdf.test')).toBeVisible();

    const adminRow = page.locator('tr', {
      has: page.getByText('admin@pcdf.test'),
    });
    await adminRow.getByRole('button', { name: 'Resetar senha' }).click();

    await expect(
      page.getByRole('heading', { name: /Resetar senha — admin/ }),
    ).toBeVisible();
    await expect(page.getByLabel('Nova senha do alvo')).toBeVisible();

    await expect(page).toHaveScreenshot('admin-users-reset-modal.png', {
      fullPage: true,
    });
  });

  test('redirects an investigator who deep-links to /admin/users', async ({
    page,
  }) => {
    await loginAndGoTo(page, INVESTIGATOR_EMAIL, '/admin/users');

    await expect(
      page.getByRole('heading', { name: 'Gerenciar usuários' }),
    ).toHaveCount(0);
  });
});
