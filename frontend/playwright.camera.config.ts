import { defineConfig } from '@playwright/test'
import base from './playwright.config'

// Every API in this suite is intercepted; it cannot write to the experience environment.
export default defineConfig({
  ...base,
  testMatch: /device-monitor\.spec\.ts/,
  use: { ...base.use, baseURL: 'http://127.0.0.1:5188' },
  webServer: {
    command: 'npm run dev -- --port 5188 --strictPort',
    url: 'http://127.0.0.1:5188/login',
    reuseExistingServer: !process.env.CI,
    env: { API_PROXY_TARGET: 'http://127.0.0.1:9' },
  },
})
