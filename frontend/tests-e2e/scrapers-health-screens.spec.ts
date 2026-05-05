import { expect, test, type Page } from '@playwright/test';

/**
 * Issue #179 — visual regression baselines for the Saúde dos Scrapers
 * dashboard (``/admin/scrapers``).
 *
 * Coverage:
 *   - Default administrator view — all four mock sources, one per
 *     status colour (ACTIVE / DEGRADED / BROKEN / UNKNOWN). The
 *     "Atualizado em ..." cell renders runtime ``new Date()`` so we
 *     mask it out of the screenshot to keep the baseline stable.
 *   - Investigator deep-link redirected by RoleGuard (DOM only).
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

test.describe('Scrapers health dashboard', () => {
  test('renders the default populated grid for the administrator', async ({
    page,
  }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/admin/scrapers');

    await expect(
      page.getByRole('heading', { name: 'Saúde dos scrapers' }),
    ).toBeVisible();
    await expect(page.getByText('cnpj-public-registry')).toBeVisible();
    await expect(page.getByText('darkweb-mirror-pool')).toBeVisible();

    // All four status badges visible at once — proves the colour-code
    // matrix renders correctly in one screenshot.
    await expect(page.getByText('Ativo')).toBeVisible();
    await expect(page.getByText('Degradado')).toBeVisible();
    await expect(page.getByText('Quebrado')).toBeVisible();
    await expect(page.getByText('Desconhecido')).toBeVisible();

    await expect(page).toHaveScreenshot('scrapers-health-default.png', {
      fullPage: true,
      // The "Atualizado em ..." line is real-time wall clock — mask
      // it so the baseline doesn't drift across runs.
      mask: [page.locator('.scrapers-refreshed-line')],
    });
  });

  test('redirects an investigator who deep-links to /admin/scrapers', async ({
    page,
  }) => {
    await loginAndGoTo(page, INVESTIGATOR_EMAIL, '/admin/scrapers');

    await expect(
      page.getByRole('heading', { name: 'Saúde dos scrapers' }),
    ).toHaveCount(0);
  });
});
