import { expect, test, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'
const env = Object.fromEntries(
  readFileSync(process.env.CAPYIOT_CREDENTIAL_FILE ?? '../.env', 'utf8')
    .split(/\r?\n/)
    .filter((l) => l && !l.startsWith('#'))
    .map((l) => {
      const i = l.indexOf('=')
      return [l.slice(0, i), l.slice(i + 1)]
    }),
)
async function login(page: Page) {
  await page.goto('/login')
  await page.getByLabel('账号', { exact: true }).fill('supervisor')
  await page.getByLabel('密码', { exact: true }).fill(env.DEMO_ADMIN_PASSWORD!)
  await page.getByRole('button', { name: '进入工作台' }).click()
  await expect(page).toHaveURL(/\/dashboard$/)
}

test('AC-01: overview failure leaves all four action queues available without acceptance authority', async ({
  page,
}) => {
  await login(page)
  await page.route('**/api/v1/devices/summary*', (route) =>
    route.fulfill({ status: 503, json: { code: 'DEPENDENCY_DOWN', message: '概览依赖暂不可用' } }),
  )
  await page.reload()
  await expect(page.getByText('概览依赖暂不可用')).toBeVisible()
  for (const name of ['待研判故障', '待派工', '待独立验收', '待核查关闭'])
    await expect(page.getByRole('heading', { name, exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /验收通过|提交验收结果/ })).toHaveCount(0)
})

test('AC-04 and UE-04: registration protects dirty input, traps focus, restores origin and keeps narrow pages usable', async ({
  page,
}) => {
  await login(page)
  await page.goto('/devices')
  const trigger = page.getByRole('button', { name: '登记设备', exact: true })
  await trigger.click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('资产编号', { exact: true }).fill('DRAFT-UNSAVED')
  await page.keyboard.press('Escape')
  await expect(dialog.getByText('还有未保存的内容。')).toBeVisible()
  await dialog.getByRole('button', { name: '继续编辑' }).click()
  await expect(dialog.getByLabel('资产编号', { exact: true })).toHaveValue('DRAFT-UNSAVED')
  for (let i = 0; i < 14; i++) await page.keyboard.press('Tab')
  expect(await dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true)
  await page.keyboard.press('Escape')
  await dialog.getByRole('button', { name: '放弃并关闭' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(trigger).toBeFocused()
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.locator('.page-header h1')).toBeVisible()
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1),
  ).toBe(true)
})

test('AC-13: audit uses exact scoped reads and never requests administrative identities', async ({
  page,
}) => {
  await login(page)
  const users: string[] = []
  page.on('request', (r) => {
    if (/\/api\/v1\/users(?:[?\/]|$)/.test(r.url())) users.push(r.url())
  })
  await page.goto('/operation-records')
  await expect(page.getByRole('heading', { name: '操作记录', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /导出|删除|重放/ })).toHaveCount(0)
  await expect(page.getByRole('link', { name: '账号与授权', exact: true })).toHaveCount(0)
  expect(users).toEqual([])
})

test('AC-10/12: opening helper and connection context performs no commands or model runs', async ({
  page,
}) => {
  await login(page)
  const writes: string[] = []
  page.on('request', (r) => {
    if (r.method() === 'POST' && r.url().includes('/api/v1/'))
      writes.push(new URL(r.url()).pathname)
  })
  await page.goto('/scenarios')
  await expect(page.getByText('三个状态分别核查')).toBeVisible()
  await page.goto('/assistant')
  await expect(page.locator('.page-header h1')).toBeVisible()
  await expect(page.getByRole('button', { name: /自动维修|直接执行维修/ })).toHaveCount(0)
  expect(writes).toEqual([])
})

test('AC-14: login has no business shell and returns to the protected authorized route', async ({
  page,
}) => {
  await page.goto('/events?deviceId=unknown-device')
  await expect(page).toHaveURL(/login\?redirect=/)
  await expect(page.locator('.sidebar')).toHaveCount(0)
  await page.getByLabel('账号', { exact: true }).fill('supervisor')
  await page.getByLabel('密码', { exact: true }).fill(env.DEMO_ADMIN_PASSWORD!)
  await page.getByRole('button', { name: '进入工作台' }).click()
  await expect(page).toHaveURL(/events\?deviceId=unknown-device/)
  await expect(page.getByRole('button', { name: /注册|重置密码/ })).toHaveCount(0)
})
