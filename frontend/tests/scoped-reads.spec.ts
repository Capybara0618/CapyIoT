import { expect, test } from '@playwright/test'

test('shared GET cancellation belongs to each subscriber and never cancels another view', async ({ page }) => {
  await page.goto('/login')
  const result = await page.evaluate(async () => {
    const { SharedReadPool } = await import(/* @vite-ignore */ String('/src/sharedReadPool.ts'))
    const pool = new SharedReadPool()
    let calls = 0, upstreamAborted = false
    let complete!: (value: string) => void
    const load = (signal: AbortSignal) => {
      ++calls
      signal.addEventListener('abort', () => { upstreamAborted = true })
      return new Promise<string>(resolve => { complete = resolve })
    }
    const one = new AbortController(), two = new AbortController()
    const first = pool.read('same', load, one.signal).catch((e: Error) => e.name)
    const second = pool.read('same', load, two.signal)
    await Promise.resolve()
    one.abort()
    const canceled = await first
    complete('latest')
    return { calls, canceled, second: await second, upstreamAborted }
  })
  expect(result).toEqual({ calls: 1, canceled: 'AbortError', second: 'latest', upstreamAborted: false })
})

test('a delayed old-session unauthorized response cannot sign out the new account', async ({ page }) => {
  let release!: () => void, entered!: () => void
  const started = new Promise<void>(resolve => { entered = resolve })
  const gate = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/v1/late-session', async route => {
    entered()
    await gate
    await route.fulfill({ status: 401, json: { code: 'SESSION_INVALID', message: 'expired' } })
  })
  await page.goto('/login')
  await page.evaluate(async () => {
    const { request } = await import(/* @vite-ignore */ String('/src/api.ts'))
    sessionStorage.setItem('capyiot.token', 'old-session')
    ;(window as unknown as { late: Promise<string> }).late = request('/late-session').then(() => 'unexpected', (e: Error) => e.name)
  })
  await started
  await page.evaluate(() => {
    sessionStorage.setItem('capyiot.token', 'new-session')
    window.dispatchEvent(new Event('capyiot:session-changed'))
  })
  release()
  expect(await page.evaluate(() => (window as unknown as { late: Promise<string> }).late)).toBe('AbortError')
  expect(await page.evaluate(() => sessionStorage.getItem('capyiot.token'))).toBe('new-session')
})
