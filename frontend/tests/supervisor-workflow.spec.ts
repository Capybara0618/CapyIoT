import { expect, test, type Browser, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'

test.skip(
  process.env.CAPYIOT_AGENT_LIVE_TESTS !== 'true',
  'Requires the isolated offline verification stack',
)
const env = Object.fromEntries(
  readFileSync(process.env.CAPYIOT_CREDENTIAL_FILE ?? '../.env', 'utf8')
    .split(/\r?\n/)
    .filter((l) => l.includes('='))
    .map((l) => [l.slice(0, l.indexOf('=')), l.slice(l.indexOf('=') + 1)]),
)
async function login(browser: Browser, role: string) {
  const context = await browser.newContext({
    baseURL: process.env.CAPYIOT_BASE_URL ?? 'http://127.0.0.1:8088',
  })
  const page = await context.newPage()
  await page.goto('/login')
  await page.getByLabel('账号', { exact: true }).fill(role)
  await page
    .getByLabel('密码', { exact: true })
    .fill(role === 'supervisor' ? env.DEMO_ADMIN_PASSWORD! : env.DEMO_OPERATOR_PASSWORD!)
  await page.getByRole('button', { name: '进入工作台' }).click()
  await expect(page).toHaveURL(/\/dashboard$/)
  return page
}
async function waitCommand(page: Page, path: string, act: () => Promise<unknown>) {
  const response = page.waitForResponse(
    (r) => new URL(r.url()).pathname === '/api/v1' + path && r.request().method() === 'POST',
  )
  await act()
  const result = await response
  expect(result.ok(), await result.text()).toBe(true)
  await page.waitForLoadState('networkidle')
  return (await result.json()).data
}

test('supervisor creates and assigns one order, repairer handles it, independent acceptor closes it, supervisor only follows progress', async ({
  browser,
}) => {
  test.setTimeout(90000)
  const supervisor = await login(browser, 'supervisor')
  await supervisor.goto('/workorders')
  await supervisor.getByRole('button', { name: '创建维修工单', exact: true }).click()
  await supervisor.getByRole('button', { name: '维修设备 · 搜索设备' }).click()
  await supervisor.getByLabel('维修设备搜索').fill('VIDEO-IPC1')
  await supervisor.getByRole('button', { name: '查询候选', exact: true }).click()
  await supervisor.getByRole('button', { name: /VIDEO-IPC1/ }).click()
  const main = supervisor.getByRole('combobox', { name: '主设备', exact: true })
  await main.selectOption({ index: 1 })
  await supervisor.getByRole('button', { name: '填写维修要求' }).click()
  const title = 'UE完整页面维修验收-' + Date.now()
  await supervisor.getByLabel('标题', { exact: true }).fill(title)
  await supervisor
    .getByLabel('问题描述', { exact: true })
    .fill('人工核查设备运行情况，记录处置结果')
  await supervisor
    .getByLabel('预期结果', { exact: true })
    .fill('核查连接、业务数据并由独立人员验收')
  await supervisor.getByRole('button', { name: '核对最终内容' }).click()
  const created = await waitCommand(supervisor, '/workorders', () =>
    supervisor.getByRole('button', { name: '确认创建正式工单' }).click(),
  )
  const id = created.workOrderId
  const dialog = supervisor.getByRole('dialog')
  await expect(dialog).toContainText(title)
  await dialog.getByRole('button', { name: '安排 / 改派维修与验收人员' }).click()
  await dialog.getByRole('combobox', { name: '维修人', exact: true }).selectOption({ index: 1 })
  await dialog.getByRole('combobox', { name: '独立验收人', exact: true }).selectOption({ index: 1 })
  await waitCommand(supervisor, `/workorders/${id}/assign`, () =>
    dialog.getByRole('button', { name: '指派任务', exact: true }).click(),
  )
  await expect(supervisor).toHaveURL(new RegExp('id=' + id))
  await expect(dialog.getByRole('button', { name: '提交验收结果' })).toHaveCount(0)
  const repairer = await login(browser, 'repairer')
  await repairer.goto('/workorders?id=' + id)
  await waitCommand(repairer, `/workorders/${id}/accept`, () =>
    repairer.getByRole('button', { name: '接单', exact: true }).click(),
  )
  await waitCommand(repairer, `/workorders/${id}/start`, () =>
    repairer.getByRole('button', { name: '开始维修', exact: true }).click(),
  )
  await repairer.getByLabel('记录内容', { exact: true }).fill('已现场核查并记录设备当前状态')
  await waitCommand(repairer, `/workorders/${id}/repair-records`, () =>
    repairer.getByRole('button', { name: '保存记录', exact: true }).click(),
  )
  await expect(repairer.getByRole('button', { name: '提交验收', exact: true })).toBeEnabled()
  await repairer.getByLabel('完工总结', { exact: true }).fill('核查完成，请独立验收')
  await repairer.getByLabel(/的处置结果/).fill('连接和业务状态核查完成')
  await waitCommand(repairer, `/workorders/${id}/submit-completion`, () =>
    repairer.getByRole('button', { name: '提交验收', exact: true }).click(),
  )
  const acceptor = await login(browser, 'acceptor')
  await acceptor.goto('/workorders?id=' + id)
  const acceptance = acceptor.getByRole('dialog')
  await expect(acceptance.getByRole('button', { name: '提交验收结果' })).toBeDisabled()
  for (const checkbox of await acceptance.getByRole('checkbox').all()) await checkbox.check()
  await acceptance.getByLabel('验收说明', { exact: true }).fill('独立核查完成，符合预期')
  await waitCommand(acceptor, `/workorders/${id}/acceptance`, () =>
    acceptance.getByRole('button', { name: '提交验收结果' }).click(),
  )
  await supervisor.reload()
  await expect(supervisor.getByRole('dialog')).toContainText('已关闭')
  await expect(supervisor.getByRole('button', { name: '提交验收结果' })).toHaveCount(0)
  await expect(supervisor.getByRole('dialog')).toContainText('独立核查完成，符合预期')
  await Promise.all([
    supervisor.context().close(),
    repairer.context().close(),
    acceptor.context().close(),
  ])
})
