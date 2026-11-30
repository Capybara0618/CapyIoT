import { expect, test, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'

test.skip(
  process.env.CAPYIOT_LARGE_SCOPE_TESTS !== 'true',
  'Requires measure_supervisor.py isolated fixtures',
)
const config = Object.fromEntries(
  readFileSync(process.env.CAPYIOT_CREDENTIAL_FILE ?? '../.env', 'utf8')
    .split(/\r?\n/)
    .filter((l) => l.includes('='))
    .map((l) => [l.slice(0, l.indexOf('=')), l.slice(l.indexOf('=') + 1)]),
)
async function login(page: Page) {
  await page.goto('/login')
  await page.getByLabel('账号', { exact: true }).fill('ue-perf-120')
  await page.getByLabel('密码', { exact: true }).fill(config.DEMO_ADMIN_PASSWORD!)
  await page.getByRole('button', { name: '进入工作台' }).click()
  await expect(page).toHaveURL(/\/dashboard$/)
}
test('AC-03/05/09: the 101st device is searchable as an asset, topology center and explicitly chosen MAIN', async ({
  page,
}) => {
  await login(page)
  await page.goto('/devices/manage')
  await expect(page.getByText(/共 120 台/)).toBeVisible()
  await page.getByLabel('搜索设备').fill('UE-120-0100')
  await page.getByRole('button', { name: '查询', exact: true }).click()
  const row = page.locator('tbody tr').filter({ hasText: 'UE-120-0100' })
  await expect(row).toHaveCount(1)
  await row.getByRole('button', { name: '详情', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('UE-120-0100')
  await page.getByRole('dialog').getByRole('button', { name: '关闭详情' }).click()
  await page.goto('/devices/relations')
  await page.getByRole('button', { name: '中心设备 · 搜索设备' }).click()
  await page.getByLabel('中心设备搜索').fill('UE-120-0100')
  await page.getByRole('button', { name: '查询候选', exact: true }).click()
  await page.getByRole('button', { name: /UE-120-0100 · UE-120-0100/ }).click()
  await page.getByRole('button', { name: '查看', exact: true }).click()
  await expect(page.locator('.video-error')).toHaveCount(0)
  await expect(page).toHaveURL(/deviceId=UE-120-0100/)
  await page.goto('/workorders')
  await page.getByRole('button', { name: '创建维修工单', exact: true }).click()
  await page.getByRole('button', { name: '维修设备 · 搜索设备' }).click()
  await page.getByLabel('维修设备搜索').fill('UE-120-0100')
  await page.getByRole('button', { name: '查询候选', exact: true }).click()
  await page.getByRole('button', { name: /UE-120-0100 · UE-120-0100/ }).click()
  await page.getByRole('button', { name: '移除设备 UE-120-0100' }).click()
  await expect(
    page.getByRole('combobox', { name: '主设备', exact: true }).locator('option'),
  ).toHaveCount(1)
  await page.getByRole('button', { name: /UE-120-0100 · UE-120-0100/ }).click()
  await page.getByRole('button', { name: '填写维修要求' }).click()
  await expect(page.getByRole('alert')).toContainText('明确指定一台主设备')
  await page.getByRole('combobox', { name: '主设备', exact: true }).selectOption('UE-120-0100')
  await page.getByRole('button', { name: '填写维修要求' }).click()
  await expect(page.getByLabel('标题', { exact: true })).toBeVisible()
})
test('AC-13: explicit park narrowing rejects an unauthorized park without returning another park total', async ({
  page,
}) => {
  await login(page)
  const results = await page.evaluate(async () => {
    const headers = { Authorization: 'Bearer ' + sessionStorage.getItem('capyiot.token') }
    return await Promise.all(
      ['/devices', '/incidents', '/workorders', '/events', '/audit-records'].map(async (path) => {
        const r = await fetch('/api/v1' + path + '?parkId=UE-PERF-1000', { headers })
        return { status: r.status, data: (await r.json()).data }
      }),
    )
  })
  for (const result of results) {
    expect(result.status).toBe(403)
    expect(result.data).toBeFalsy()
  }
})
