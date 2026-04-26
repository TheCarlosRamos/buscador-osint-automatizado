import { defineConfig, devices } from '@playwright/test';

/**
 * Playwright config for visual regression / golden screenshot tests.
 *
 * Boots the production preview build of the Vite app in mock mode so the
 * tests don't need the backend running. CI runs this on a Linux runner;
 * snapshot baselines are committed under tests-e2e/__screenshots__/.
 *
 * Run locally (Node ≥ 20.19 required for Vite preview):
 *   npm run test:e2e                       # execute and diff against baselines
 *   npm run test:e2e:update-snapshots      # regenerate baselines
 */
export default defineConfig({
  testDir: './tests-e2e',
  snapshotDir: './tests-e2e/__screenshots__',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  reporter: [['list'], ['html', { open: 'never' }]],

  use: {
    baseURL: 'http://localhost:4173',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    viewport: { width: 1280, height: 800 },
  },

  expect: {
    toHaveScreenshot: {
      // Allow tiny rendering differences (~0.5%) so anti-aliasing or font
      // hinting differences across CI agents don't fail the build.
      maxDiffPixelRatio: 0.005,
      animations: 'disabled',
    },
  },

  projects: [
    {
      name: 'chromium-desktop',
      use: { ...devices['Desktop Chrome'] },
    },
  ],

  webServer: {
    // Build then preview — uses the production bundle so screenshots reflect
    // what real users see, not the dev-mode HMR shell.
    command: 'npm run build && npx vite preview --host 127.0.0.1 --port 4173',
    url: 'http://localhost:4173',
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    env: {
      VITE_USE_MOCK_API: 'true',
      VITE_MOCK_API_DELAY_MS: '0',
    },
  },
});
