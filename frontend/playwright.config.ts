import { defineConfig, devices } from '@playwright/test'

/**
 * End-to-end tests against the running Vite dev server (which proxies /api
 * to the FastAPI backend on :8000). Start both first, or let `webServer`
 * start Vite; the API must already be running. See docs/FRONTEND_TESTING.md.
 *
 * BASE_URL overrides the target, e.g. a `vite preview` or deployed build.
 */
const BASE_URL = process.env.BASE_URL ?? 'http://localhost:3000'
// PW_CHANNEL=chromium uses Playwright's own browser (`npx playwright install chromium`).
const channel = process.env.PW_CHANNEL ?? 'chrome'
const browser = channel === 'chromium' ? {} : { channel }

export default defineConfig({
  testDir: './e2e',
  outputDir: './test-results',
  timeout: 120_000,
  expect: { timeout: 15_000 },
  fullyParallel: true,
  // The simulator endpoints are CPU heavy; too many workers just queue on the API.
  workers: process.env.PW_WORKERS ? Number(process.env.PW_WORKERS) : 3,
  retries: process.env.CI ? 1 : 0,
  forbidOnly: !!process.env.CI,
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],
  use: {
    baseURL: BASE_URL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    reducedMotion: 'no-preference',
  },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'], ...browser, viewport: { width: 1440, height: 900 } } },
    {
      name: 'tablet',
      use: { ...devices['Desktop Chrome'], ...browser, viewport: { width: 820, height: 1180 }, hasTouch: true, isMobile: false },
    },
    {
      name: 'mobile',
      use: { ...devices['Desktop Chrome'], ...browser, viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 3 },
    },
  ],
  webServer: {
    command: 'npm run dev -- --port 3000 --strictPort',
    url: BASE_URL,
    reuseExistingServer: true,
    timeout: 60_000,
  },
})
