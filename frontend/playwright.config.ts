import { defineConfig } from '@playwright/test'

// Business-writing browser suites must use an isolated acceptance environment.
const baseURL = process.env.CAPYIOT_BASE_URL ?? 'http://127.0.0.1:18088'
const target = new URL(baseURL)
if (
  ['localhost', '127.0.0.1', '[::1]'].includes(target.hostname) &&
  ['8088', '8443'].includes(target.port)
)
  throw new Error('自动化业务验收禁止连接日常体验环境，请使用独立验收环境端口')

export default defineConfig({
  testDir: './tests',
  testMatch:
    process.env.CAPYIOT_LEGACY_TESTS === 'true'
      ? /.*\.spec\.ts/
      : /(role-experience|supervisor-workflow|supervisor-experience|supervisor-workbench|supervisor-filters|incident-detail|device-monitor|video-platform|microservices-feedback|observability|agent-workspace|agent-draft|agent-chat(?:-live)?)\.spec\.ts/,
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: 'list',
  use: {
    baseURL,
    browserName: 'chromium',
    launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH },
    trace: 'retain-on-failure',
  },
})
