import { expect, test } from '@playwright/test';

/**
 * Visual regression / golden screenshot tests.
 *
 * Run against the production Vite build in mock mode — the mock branch of
 * frontend/src/api/auth.ts always succeeds with a deterministic token pair
 * and user, so no backend is required. PNG baselines live under
 * tests-e2e/__screenshots__/.
 *
 * Regenerate baselines after an intentional UI change:
 *   npm run test:e2e:update-snapshots
 *
 * Coverage:
 *   - /login empty state (visual)
 *   - protected /  redirects to /login when unauthenticated
 *   - login flow lands on the dashboard (visual)
 *   - logout returns to /login and tokens don't persist across reload
 *
 * Out of scope (TODO follow-up):
 *   - Login error-alert screenshot. Mock mode short-circuits before the
 *     network call, so page.route() can't be used to force a 401. This
 *     needs a real-API Playwright project that intercepts every auth call.
 */

test.describe('Auth screens', () => {
  test('login page renders the empty form', async ({ page }) => {
    await page.goto('/login');

    await expect(
      page.getByRole('heading', { name: 'Buscador OSINT' }),
    ).toBeVisible();
    await expect(page.getByLabel('E-mail')).toBeVisible();
    await expect(page.getByLabel('Senha')).toBeVisible();
    await expect(
      page.getByRole('button', { name: 'Entrar' }),
    ).toBeVisible();

    await expect(page).toHaveScreenshot('login-empty.png', {
      fullPage: true,
    });
  });

  test('protected route redirects to /login when unauthenticated', async ({
    page,
  }) => {
    await page.goto('/');
    await expect(page).toHaveURL(/\/login$/);
    await expect(
      page.getByRole('heading', { name: 'Buscador OSINT' }),
    ).toBeVisible();
  });

  test('dashboard renders the authenticated user card after login', async ({
    page,
  }) => {
    await page.goto('/login');

    await page.getByLabel('E-mail').fill('admin@pcdf.example.com');
    await page.getByLabel('Senha').fill('any-password');
    await page.getByRole('button', { name: 'Entrar' }).click();

    await expect(
      page.getByRole('heading', { name: 'Painel inicial' }),
    ).toBeVisible();
    // ``Administrador Mock`` and ``ADMINISTRATOR`` appear both in the
    // sidebar and the identity card on the dashboard — strict-mode
    // ``getByText`` fails on multiple matches, so scope to first.
    await expect(page.getByText('Administrador Mock').first()).toBeVisible();
    await expect(page.getByText('admin@pcdf.test')).toBeVisible();
    await expect(page.getByText('ADMINISTRATOR').first()).toBeVisible();
    await expect(page.getByRole('button', { name: 'Sair' })).toBeVisible();

    await expect(page).toHaveScreenshot('dashboard-authenticated.png', {
      fullPage: true,
    });
  });

  test('logout returns to /login and tokens do not persist across reload', async ({
    page,
  }) => {
    await page.goto('/login');
    await page.getByLabel('E-mail').fill('admin@pcdf.example.com');
    await page.getByLabel('Senha').fill('any-password');
    await page.getByRole('button', { name: 'Entrar' }).click();
    await expect(
      page.getByRole('heading', { name: 'Painel inicial' }),
    ).toBeVisible();

    await page.getByRole('button', { name: 'Sair' }).click();

    await expect(page).toHaveURL(/\/login$/);

    // Reload — should still be on /login because tokens live only in memory
    // (issue #82). If localStorage were still in use, this would land on /.
    await page.reload();
    await expect(page).toHaveURL(/\/login$/);
    await expect(
      page.getByRole('heading', { name: 'Buscador OSINT' }),
    ).toBeVisible();
  });
});
