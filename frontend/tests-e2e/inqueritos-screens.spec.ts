import { expect, test, type Page } from '@playwright/test';

/**
 * Issue #216 — visual regression baselines for the Inquéritos list.
 *
 * Mirrors :file:`searches-screens.spec.ts`. Runs against the production
 * Vite preview in mock mode; the mock branches of
 * ``frontend/src/api/auth.ts`` + ``frontend/src/api/inquiries.ts``
 * honour the login e-mail to pick a role and apply the same RBAC scope
 * the real backend applies for ``GET /api/inquiries``.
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

test.describe('Inquéritos list', () => {
  test('renders the default populated list for the administrator', async ({
    page,
  }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/inquiries');

    await expect(page.getByRole('heading', { name: 'Inquéritos' })).toBeVisible();
    // All four mock inquiries surface for the administrator.
    await expect(page.getByText('0001-2026.0001.12345.0001')).toBeVisible();
    await expect(page.getByText('0001-2026.0001.12346.0001')).toBeVisible();
    await expect(page.getByText('0002-2025.0001.99999.0001')).toBeVisible();
    await expect(page.getByText('0003-2026.0001.55555.0001')).toBeVisible();
    await expect(
      page.getByText(/Mostrando 4 de 4 inquéritos/),
    ).toBeVisible();

    await expect(page).toHaveScreenshot('inquiries-list-default.png', {
      fullPage: true,
    });
  });

  test('renders the catalog filtered by status=open', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/inquiries');
    await expect(page.getByText('0001-2026.0001.12345.0001')).toBeVisible();

    await page.getByLabel('Status').selectOption('open');
    await page.getByRole('button', { name: 'Aplicar filtros' }).click();

    // ALPHA + the implicit-create row are open, BRAVO closed, DELTA suspended → 2 visible.
    await expect(page.getByText('0001-2026.0001.12345.0001')).toBeVisible();
    await expect(page.getByText('0001-2026.0001.12346.0001')).toBeVisible();
    await expect(
      page.getByText(/Mostrando 2 de 2 inquéritos/),
    ).toBeVisible();

    await expect(page).toHaveScreenshot(
      'inquiries-list-filtered-status-open.png',
      { fullPage: true },
    );
  });

  test('renders the no-results-for-filters empty state', async ({ page }) => {
    await loginAndGoTo(page, ADMIN_EMAIL, '/inquiries');
    await expect(page.getByText('0001-2026.0001.12345.0001')).toBeVisible();

    await page.getByLabel('Número do inquérito').fill('___NO_MATCH_INQ___');
    await page.getByRole('button', { name: 'Aplicar filtros' }).click();

    await expect(
      page.getByText('Nenhum resultado para os filtros'),
    ).toBeVisible();

    await expect(page).toHaveScreenshot('inquiries-list-no-results.png', {
      fullPage: true,
    });
  });

  test('renders the investigator-scoped subset when logged in as investigator', async ({
    page,
  }) => {
    await loginAndGoTo(page, INVESTIGATOR_EMAIL, '/inquiries');

    // Investigator (id=2) is linked to inquiry 5001 + 5002 in the mock
    // catalogue (linkedSearchCreatorIds=[2]).
    await expect(page.getByText('0001-2026.0001.12345.0001')).toBeVisible();
    await expect(page.getByText('0001-2026.0001.12346.0001')).toBeVisible();
    // The other rows (Supervisor's 5003 + Admin's 5004) are absent.
    await expect(page.getByText('0002-2025.0001.99999.0001')).toHaveCount(0);
    await expect(page.getByText('0003-2026.0001.55555.0001')).toHaveCount(0);
    await expect(
      page.getByText(/Mostrando 2 de 2 inquéritos/),
    ).toBeVisible();

    await expect(page).toHaveScreenshot(
      'inquiries-list-investigator-scope.png',
      { fullPage: true },
    );
  });

  test('renders the full catalog when logged in as supervisor', async ({
    page,
  }) => {
    await loginAndGoTo(page, SUPERVISOR_EMAIL, '/inquiries');

    // Mock-mode supervisor sees the full catalogue (the real backend
    // applies team scope; the mock takes the same simplification as
    // ``searches-screens.spec.ts``).
    await expect(page.getByText('0001-2026.0001.12345.0001')).toBeVisible();
    await expect(
      page.getByText(/Mostrando 4 de 4 inquéritos/),
    ).toBeVisible();

    await expect(page).toHaveScreenshot(
      'inquiries-list-supervisor-scope.png',
      { fullPage: true },
    );
  });
});
