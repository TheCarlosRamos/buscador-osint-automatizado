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
 * Screenshot deliverables for issues #14 / #63 / #64.
 *
 * Distinct from the visual-regression baseline specs (these write PNGs
 * to ``documentation/screenshots/issue-14/`` so the PR body can link to
 * them — there is no diff against a stored baseline). Runs against the
 * production preview in mock mode (``VITE_USE_MOCK_API=true``), driven
 * by the same login fixtures the other screen specs use.
 */

const ADMIN_EMAIL = 'admin@pcdf.example.com';
const VALID_INQUIRY = '0001-2026.0001.12345.0001';
const VALID_CPF = '111.444.777-35';

const SCREENSHOTS_DIR = '../documentation/screenshots/issue-14';

test.describe('Investigator workflow — deliverable screenshots', () => {
  test('captures the new-search empty state, invalid CPF, and submission', async ({
    page,
  }) => {
    await loginAs(page, ADMIN_EMAIL);

    // SPA navigation: click the Nova busca link from the list page.
    await page.getByRole('link', { name: '+ Nova busca' }).click();
    await expect(
      page.getByRole('heading', { name: 'Nova busca' }),
    ).toBeVisible();
    await page.screenshot({
      path: `${SCREENSHOTS_DIR}/new-search-empty.png`,
      fullPage: true,
    });

    // Invalid CPF + missing inquiry — both touched.
    await page.getByLabel('Número do inquérito *').click();
    await page.getByLabel('Número do inquérito *').blur();
    await page.getByLabel('CPF', { exact: false }).fill('11111111111');
    await page.getByLabel('CPF', { exact: false }).blur();
    await page.screenshot({
      path: `${SCREENSHOTS_DIR}/new-search-invalid.png`,
      fullPage: true,
    });

    // Fill correctly and submit.
    await page.getByLabel('CPF', { exact: false }).fill('');
    await page.getByLabel('CPF', { exact: false }).fill(VALID_CPF);
    await page.getByLabel('Número do inquérito *').fill(VALID_INQUIRY);
    await page.getByLabel('Nome completo').fill('Joana da Silva');
    await page.screenshot({
      path: `${SCREENSHOTS_DIR}/new-search-filled.png`,
      fullPage: true,
    });
  });

  test('captures the progress page across its three primary states', async ({
    page,
  }) => {
    await loginAs(page, ADMIN_EMAIL);

    // Submit a search → mock dispatcher seeds the lifecycle.
    await page.getByRole('link', { name: '+ Nova busca' }).click();
    await page.getByLabel('Número do inquérito *').fill(VALID_INQUIRY);
    await page.getByLabel('Nome completo').fill('Joana da Silva');
    await page.getByRole('button', { name: 'Iniciar busca' }).click();

    await expect(page.getByText(/Busca #/)).toBeVisible({ timeout: 5_000 });
    // Connecting / first events.
    await page.screenshot({
      path: `${SCREENSHOTS_DIR}/progress-connecting.png`,
      fullPage: true,
    });

    // Wait until at least one scraper card surfaces (DODF in the fixture).
    await expect(page.getByText('DODF')).toBeVisible({ timeout: 5_000 });
    await page.screenshot({
      path: `${SCREENSHOTS_DIR}/progress-mixed-states.png`,
      fullPage: true,
    });

    // Wait for the results summary + dossier panel.
    await expect(
      page.getByRole('heading', { name: 'Resumo dos resultados' }),
    ).toBeVisible({ timeout: 10_000 });
    await page.screenshot({
      path: `${SCREENSHOTS_DIR}/progress-completed-results.png`,
      fullPage: true,
    });

    // Trigger dossier generation and capture the in-progress + ready states.
    await page.getByRole('button', { name: 'Gerar dossiê' }).click();
    // The mock takes ~1.8s to flip to 'final'; capture the in-progress
    // first.
    await page.waitForTimeout(200);
    await page.screenshot({
      path: `${SCREENSHOTS_DIR}/dossier-in-progress.png`,
      fullPage: true,
    });
    await expect(page.getByText(/Dossiê pronto/)).toBeVisible({
      timeout: 5_000,
    });
    await page.screenshot({
      path: `${SCREENSHOTS_DIR}/dossier-ready.png`,
      fullPage: true,
    });
  });

  test('captures the Minhas Buscas list with the Nova Busca button', async ({
    page,
  }) => {
    await loginAs(page, ADMIN_EMAIL);

    // After login we land on /searches; the Nova busca link wraps a
    // gold Button so the role-based query is for the Link, not the
    // Button itself.
    await expect(
      page.getByRole('link', { name: '+ Nova busca' }),
    ).toBeVisible();
    await page.screenshot({
      path: `${SCREENSHOTS_DIR}/minhas-buscas-with-nova-busca.png`,
      fullPage: true,
    });
  });
});
