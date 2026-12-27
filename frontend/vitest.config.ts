import { defineConfig } from 'vitest/config'

// Unit tests for pure helpers. Kept apart from vite.config.ts so the
// Playwright specs in e2e/ are never picked up by vitest.
export default defineConfig({
  test: {
    include: ['src/**/*.test.ts'],
    environment: 'node',
  },
})
