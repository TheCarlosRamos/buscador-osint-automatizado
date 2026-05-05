import { expect, test, type Page } from '@playwright/test';

async function loginAs(page: Page, email: string): Promise<void> {
  // Tokens live ONLY in memory (issue #62); ``page.goto`` triggers a
  // hard reload that wipes them. The flow below stays on the initial
  // load and uses the LoginPage's navigate-on-success to reach
  // ``/searches`` — every subsequent navigation must use SPA links
  // (page.click on Link elements), never page.goto, or we'll bounce
  // back to /login.
  await page.goto('/searches');
  await page.getByLabel('E-mail').fill(email);
  await page.getByLabel('Senha').fill('any-password');
  await Promise.all([
    page.waitForURL((url) => !url.pathname.includes('/login'), {
      timeout: 10_000,
    }),
    page.getByRole('button', { name: 'Entrar' }).click(),
  ]);
}

/**
 * Visual-regression baselines for issues #14 / #63 / #64 (#212 bundled
 * with #216).
 *
 * Each test asserts ``expect(page).toHaveScreenshot(...)`` against a
 * stored baseline under ``tests-e2e/__screenshots__/``. The deliverable
 * PNGs in ``documentation/screenshots/issue-14/`` are still maintained
 * separately for PR-body links — that's a one-shot capture, this is
 * the regression gate.
 *
 * Runs against the production preview in mock mode
 * (``VITE_USE_MOCK_API=true``), driven by the same login fixtures the
 * other screen specs use.
 */

const ADMIN_EMAIL = 'admin@pcdf.example.com';
const VALID_INQUIRY = '0001-2026.0001.12345.0001';

test.describe('Investigator workflow — deliverable screenshots', () => {
  test('new-search form — empty state', async ({ page }) => {
    await loginAs(page, ADMIN_EMAIL);
    await page.getByRole('link', { name: '+ Nova busca' }).click();
    await expect(
      page.getByRole('heading', { name: 'Nova busca' }),
    ).toBeVisible();
    await expect(page).toHaveScreenshot('new-search-empty.png', {
      fullPage: true,
    });
  });

  test('new-search form — invalid CPF + missing inquiry', async ({ page }) => {
    await loginAs(page, ADMIN_EMAIL);
    await page.getByRole('link', { name: '+ Nova busca' }).click();
    await expect(
      page.getByRole('heading', { name: 'Nova busca' }),
    ).toBeVisible();

    // Touch then blur the inquiry field so the "obrigatório" message
    // renders deterministically; type an invalid CPF so its check-digit
    // error renders too.
    await page.getByLabel('Número do inquérito *').click();
    await page.getByLabel('Número do inquérito *').blur();
    await page.getByLabel('CPF', { exact: false }).fill('11111111111');
    await page.getByLabel('CPF', { exact: false }).blur();

    await expect(page).toHaveScreenshot('new-search-invalid.png', {
      fullPage: true,
    });
  });

  test('progress page — completed search with results + dossier panel', async ({
    page,
  }) => {
    await loginAs(page, ADMIN_EMAIL);
    await page.getByRole('link', { name: '+ Nova busca' }).click();
    await page.getByLabel('Número do inquérito *').fill(VALID_INQUIRY);
    await page.getByLabel('Nome completo').fill('Joana da Silva');
    await page.getByRole('button', { name: 'Iniciar busca' }).click();

    // Wait for the lifecycle to finish (mock fixtures flip to terminal
    // status in ~4s). The Resumo dos resultados card only renders once
    // the results endpoint resolves.
    await expect(
      page.getByRole('heading', { name: 'Resumo dos resultados' }),
    ).toBeVisible({ timeout: 15_000 });

    await expect(page).toHaveScreenshot('progress-completed-results.png', {
      fullPage: true,
    });
  });

  test('Minhas Buscas list — Nova busca CTA + Acompanhar links', async ({
    page,
  }) => {
    await loginAs(page, ADMIN_EMAIL);
    await expect(
      page.getByRole('link', { name: '+ Nova busca' }),
    ).toBeVisible();
    await expect(
      page.getByRole('link', { name: 'Acompanhar' }).first(),
    ).toBeVisible();
    await expect(page).toHaveScreenshot(
      'minhas-buscas-with-nova-busca.png',
      { fullPage: true },
    );
  });
});
