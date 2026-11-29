import { defineConfig } from '@playwright/test'
import base from './playwright.config'
export default defineConfig({
  ...base,
  testMatch: /scoped-reads\.spec\.ts/,
  use: { ...base.use, baseURL: process.env.CAPYIOT_READ_TEST_URL ?? 'http://127.0.0.1:5188' },
  webServer: {
    command: 'npm run dev -- --port 5188 --strictPort',
    url: 'http://127.0.0.1:5188/login',
    reuseExistingServer: !process.env.CI,
  },
})
