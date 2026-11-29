import { chromium } from '@playwright/test'
import { readFileSync, mkdirSync, writeFileSync, existsSync } from 'node:fs'
import { resolve, relative } from 'node:path'

const baseURL = process.env.CAPYIOT_BASE_URL
const destination = resolve(process.env.CAPYIOT_MEASUREMENT_DIR ?? '')
if (
  !baseURL?.startsWith('http://127.0.0.1:') ||
  !relative(resolve('../var'), destination) ||
  relative(resolve('../var'), destination).startsWith('..') ||
  existsSync(destination)
)
  throw new Error(
    'Select a loopback verification URL and a new private report directory under var/',
  )
const credentials = Object.fromEntries(
  readFileSync(process.env.CAPYIOT_CREDENTIAL_FILE, 'utf8')
    .split(/\r?\n/)
    .filter((line) => line.includes('='))
    .map((line) => [line.slice(0, line.indexOf('=')), line.slice(line.indexOf('=') + 1)]),
)
mkdirSync(destination, { recursive: true })
const browser = await chromium.launch({
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
})
const report = {
  variant: process.env.CAPYIOT_MEASUREMENT_VARIANT,
  startedAt: new Date().toISOString(),
  browserVersion: browser.version(),
  method:
    'v2: wait for required business responses and all requests to settle for 150ms; exclude the fixed stability wait, then observe two rendering frames',
  firstNavigationPolicy:
    'First sample per page recorded separately, no forced HTTP cache flush; following 20 samples form the p50/p95',
  viewport: [1440, 950],
  samples: 20,
  cases: [],
}
try {
  for (const devices of [0, 120, 1000]) {
    const context = await browser.newContext({ baseURL, viewport: { width: 1440, height: 950 } })
    const response = await context.request.post('/api/v1/auth/login', {
      data: { loginName: `ue-perf-${devices}`, password: credentials.DEMO_ADMIN_PASSWORD },
    })
    if (!response.ok()) throw new Error('Benchmark account login failed')
    const saved = (await response.json()).data
    await context.addInitScript((saved) => {
      sessionStorage.setItem('capyiot.token', saved.accessToken)
      sessionStorage.setItem('capyiot.session', JSON.stringify(saved))
    }, saved)
    const page = await context.newPage()
    for (const path of ['/dashboard', '/devices', '/alarms', '/workorders', '/events']) {
      const raw = []
      for (let index = 0; index <= 20; index++) {
        if (index > 0 || path !== '/dashboard') await page.waitForLoadState('networkidle')
        const required = {
          '/dashboard': ['/devices/summary', '/incidents', '/workorders'],
          '/devices': ['/devices', '/areas'],
          '/alarms': ['/incidents', '/anomalies'],
          '/workorders': ['/workorders'],
          '/events': ['/events'],
        }[path]
        const completed = new Set()
        let lastActivity = performance.now()
        const inflight = new Set(),
          requests = [],
          failures = []
        const begin = (r) => {
          if (r.url().includes('/api/v1/')) {
            lastActivity = performance.now()
            inflight.add(r)
            requests.push(new URL(r.url()).pathname)
          }
        }
        const end = (r) => {
          if (r.url().includes('/api/v1/')) {
            lastActivity = performance.now()
            completed.add(new URL(r.url()).pathname.replace('/api/v1', ''))
          }
          inflight.delete(r)
        }
        const failed = (r) => {
          end(r)
          failures.push(`${r.failure()?.errorText} ${new URL(r.url()).pathname}`)
        }
        const errors = (r) => {
          if (r.url().includes('/api/v1/') && r.status() >= 400)
            failures.push(`${r.status()} ${new URL(r.url()).pathname}`)
        }
        page.on('request', begin)
        page.on('requestfinished', end)
        page.on('requestfailed', failed)
        page.on('response', errors)
        const start = performance.now()
        await page.goto(path)
        await page.locator('.page-header h1').waitFor()
        const deadline = Date.now() + 30000
        while (
          (inflight.size ||
            required.some((p) => !completed.has(p)) ||
            performance.now() - lastActivity < 150) &&
          Date.now() < deadline
        )
          await page.waitForTimeout(10)
        if (inflight.size || required.some((p) => !completed.has(p)))
          throw new Error('Core page did not finish its requests')
        await page.evaluate(
          () =>
            new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
        )
        raw.push({
          ms: Math.round((performance.now() - start - 150) * 1000) / 1000,
          stabilityWaitExcludedMs: 150,
          apiRequests: requests.length,
          failures,
          cold: index === 0,
        })
        page.off('request', begin)
        page.off('requestfinished', end)
        page.off('requestfailed', failed)
        page.off('response', errors)
      }
      const sorted = raw
        .slice(1)
        .map((v) => v.ms)
        .sort((a, b) => a - b)
      report.cases.push({ devices, path, p50Ms: sorted[9], p95Ms: sorted[18], raw })
      writeFileSync(resolve(destination, 'browser.json'), JSON.stringify(report, null, 2))
      if (devices === 120)
        await page.screenshot({
          path: resolve(destination, path.slice(1) + '.png'),
          fullPage: true,
        })
    }
    // Only the current design has the independent background-read indicator.
    if (report.variant === 'current') {
      await page.goto('/devices')
      await page.waitForLoadState('networkidle')
      const feedback = []
      for (let i = 0; i < 20; i++) {
        feedback.push(
          await page.evaluate(async () => {
            const button = [...document.querySelectorAll('button')].find(
              (b) => b.textContent.trim() === '刷新',
            )
            const started = performance.now()
            button.click()
            await new Promise((resolve) => requestAnimationFrame(resolve))
            const displayed = [...document.querySelectorAll('.read-state')].some((el) =>
              el.textContent.includes('后台更新'),
            )
            return { ms: performance.now() - started, displayed }
          }),
        )
        await page.waitForLoadState('networkidle')
      }
      report.cases.push({ devices, path: 'asset-refresh-feedback', raw: feedback })
    }
    await context.request.post('/api/v1/auth/logout', {
      headers: { Authorization: 'Bearer ' + saved.accessToken },
      data: {},
    })
    await context.close()
  }
  report.finishedAt = new Date().toISOString()
} finally {
  writeFileSync(resolve(destination, 'browser.json'), JSON.stringify(report, null, 2))
  await browser.close()
}
console.log('Browser measurements saved privately: ' + destination)
