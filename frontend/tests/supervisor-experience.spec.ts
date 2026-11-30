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

test('initial loading uses a skeleton and refresh keeps the same visible records without status copy', async ({
  page,
}) => {
  await login(page)
  const pending: (() => void)[] = []
  await page.route('**/api/v1/devices?*', async (route) => {
    await new Promise<void>((resolve) => pending.push(resolve))
    await route.continue()
  })
  await page.goto('/devices/manage')
  await expect(page.locator('.read-skeleton')).toBeVisible()
  await expect(page.locator('.asset-table')).toBeHidden()
  await expect(page.locator('.breadcrumb, .read-time')).toHaveCount(0)
  pending.shift()!()
  const first = page.locator('.asset-table tbody tr').first()
  await expect(first).toBeVisible()
  const before = await first.innerText()
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.locator('.read-refresh-slot.active')).toBeVisible()
  await expect(first).toBeVisible()
  expect(await first.innerText()).toBe(before)
  await expect(page.locator('.read-skeleton')).toHaveCount(0)
  pending.shift()!()
  await expect(page.locator('.read-refresh-slot.active')).toHaveCount(0)
})

test('query changes preserve the active creation form and reduced motion disables page transitions', async ({
  page,
}) => {
  await login(page)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/devices/manage')
  await page.getByRole('button', { name: '登记设备', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('资产编号', { exact: true }).fill('UNSAVED-LOADING-REVIEW')
  await page.evaluate(async () => {
    const app = document.querySelector('#app') as HTMLElement & {
      __vue_app__?: {
        config: { globalProperties: { $router: { replace: (value: string) => Promise<unknown> } } }
      }
    }
    await app.__vue_app__!.config.globalProperties.$router.replace('/devices/manage?page=2')
  })
  await expect(dialog.getByLabel('资产编号', { exact: true })).toHaveValue('UNSAVED-LOADING-REVIEW')
  const motion = await page.locator('.asset-page').evaluate((el) => ({
    transition: getComputedStyle(el).transitionDuration,
    animation: getComputedStyle(el).animationName,
  }))
  expect(motion.transition).toBe('0s')
  expect(motion.animation).toBe('none')
})

test('mobile navigation keeps full content width and returns keyboard focus after closing', async ({
  page,
}) => {
  await login(page)
  await page.setViewportSize({ width: 390, height: 844 })
  const trigger = page.getByRole('button', { name: '打开主导航' })
  await trigger.click()
  const dialog = page.getByRole('dialog', { name: '导航', exact: true })
  await expect(dialog).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(trigger).toBeFocused()
  await trigger.click()
  await dialog.getByRole('link', { name: '设备监控', exact: true }).click()
  await expect(page).toHaveURL(/\/devices$/)
  await expect(dialog).toHaveCount(0)
  const content = await page.locator('#main-content').boundingBox()
  expect(content!.width).toBeGreaterThan(360)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.goto('/devices/manage')
  const first = page.locator('.asset-table tbody tr').first()
  await expect(first).toBeVisible()
  expect(await first.evaluate((el) => getComputedStyle(el).display)).toBe('grid')
  await first.getByRole('button', { name: '详情', exact: true }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
})

test('mobile assistant prioritizes conversation and expands history without creating a Run', async ({
  page,
}) => {
  await login(page)
  await page.setViewportSize({ width: 390, height: 844 })
  const runs: string[] = []
  page.on('request', (r) => {
    if (r.method() === 'POST' && /\/agent\//.test(r.url())) runs.push(r.url())
  })
  await page.goto('/assistant')
  await expect(page.getByRole('navigation', { name: '会话列表' })).toBeHidden()
  await page.getByRole('button', { name: '查看历史对话' }).click()
  await expect(page.getByRole('navigation', { name: '会话列表' })).toBeVisible()
  await page.getByRole('button', { name: '收起历史对话' }).click()
  await expect(page.getByLabel('运维问题', { exact: true })).toBeVisible()
  expect(runs).toEqual([])
})

test('AC-01: overview failure leaves task tabs and acceptance progress available without acceptance authority', async ({
  page,
}) => {
  await login(page)
  await page.route('**/api/v1/devices/summary*', (route) =>
    route.fulfill({ status: 503, json: { code: 'DEPENDENCY_DOWN', message: '概览依赖暂不可用' } }),
  )
  await page.reload()
  await expect(page.getByText('概览依赖暂不可用')).toBeVisible()
  for (const name of ['待研判故障', '待派工', '待核查关闭'])
    await expect(page.getByRole('tab', { name: new RegExp(name) })).toBeVisible()
  await expect(page.getByRole('heading', { name: '维修进度', exact: true })).toBeVisible()
  await expect(page.getByText('待独立验收', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /验收通过|提交验收结果/ })).toHaveCount(0)
})

test('AC-04 and UE-04: registration protects dirty input, traps focus, restores origin and keeps narrow pages usable', async ({
  page,
}) => {
  await login(page)
  await page.goto('/devices/manage')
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
    if (/\/api\/v1\/users(?:[?/]|$)/.test(r.url())) users.push(r.url())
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

test('AC-02-2: a delayed earlier order response cannot replace the most recently selected detail', async ({
  page,
}) => {
  await login(page)
  const order = (id: string) => ({
    workOrderId: id,
    workOrderNo: 'WO-' + id,
    title: '维修-' + id,
    status: 'OPEN',
    priority: 'P3',
    sourceType: 'MANUAL',
    version: 0,
    deviceItems: [],
    repairRecords: [],
    acceptanceRecords: [],
    statusHistory: [],
  })
  const ok = (data: unknown) => ({ json: { code: 'OK', data, traceId: 'fixture' } })
  let entered!: () => void, release!: () => void
  const started = new Promise<void>((r) => (entered = r)),
    gate = new Promise<void>((r) => (release = r))
  await page.route('**/api/v1/workorders?*', (r) =>
    r.fulfill(ok({ items: [order('a'), order('b')], total: 2, page: 1, size: 20 })),
  )
  await page.route('**/api/v1/workorders/a', async (r) => {
    entered()
    await gate
    await r.fulfill(ok(order('a')))
  })
  await page.route('**/api/v1/workorders/b', (r) => r.fulfill(ok(order('b'))))
  await page.goto('/workorders')
  await page
    .locator('tbody tr')
    .filter({ hasText: 'WO-a' })
    .getByRole('button', { name: '查看与处置' })
    .click()
  await started
  await page
    .locator('tbody tr')
    .filter({ hasText: 'WO-b' })
    .getByRole('button', { name: '查看与处置' })
    .click()
  await expect(page.getByRole('dialog')).toContainText('WO-b')
  const old = page.waitForResponse((r) => new URL(r.url()).pathname === '/api/v1/workorders/a')
  release()
  await old
  await expect(page.getByRole('dialog')).toContainText('WO-b')
  await expect(page.getByRole('dialog')).not.toContainText('WO-a')
})

test('AC-08: an active anomaly blocks closing, and a later command conflict preserves the reason and rechecks authority', async ({
  page,
}) => {
  await login(page)
  const incident = {
    incidentId: 'closure-fixture',
    incidentNo: 'INC-CHECK',
    title: '核查关闭',
    status: 'OPEN',
    priority: 'P3',
    rootCauseStatus: 'UNKNOWN',
    version: 1,
    anomalyLinks: [],
    evidenceReferences: [],
    workOrders: [],
  }
  let mode = 'BLOCKED',
    writes = 0
  await page.route('**/api/v1/incidents/closure-fixture', (r) =>
    r.fulfill({ json: { code: 'OK', data: incident } }),
  )
  await page.route('**/api/v1/incidents/closure-fixture/closure-check', (r) =>
    r.fulfill({
      json: {
        code: 'OK',
        data: {
          incidentId: incident.incidentId,
          incidentVersion: 1,
          checkedAt: new Date().toISOString(),
          eligible: mode === 'PASS',
          checks: ['STATE', 'ANOMALIES', 'RESERVATIONS', 'WORKORDERS', 'OBSERVATIONS'].map(
            (code) => ({
              code,
              status: code === 'ANOMALIES' ? mode : 'PASS',
              reason: code === 'ANOMALIES' && mode !== 'PASS' ? '活动异常尚未恢复' : '已核实',
              sourceCheckedAt: new Date().toISOString(),
            }),
          ),
        },
      },
    }),
  )
  await page.route('**/api/v1/incidents/closure-fixture/close', (r) => {
    writes++
    mode = 'BLOCKED'
    return r.fulfill({
      status: 409,
      json: { code: 'VERSION_CONFLICT', message: '出现新观测，需重新核查' },
    })
  })
  await page.goto('/alarms?id=closure-fixture')
  await page.getByRole('button', { name: '核查并关闭故障' }).click()
  const confirm = page.getByRole('button', { name: '确认关闭故障', exact: true })
  await expect(confirm).toBeDisabled()
  mode = 'UNKNOWN'
  await page.getByRole('button', { name: '重新核查', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('无法核实')
  await expect(confirm).toBeDisabled()
  mode = 'PASS'
  await page.getByRole('button', { name: '重新核查', exact: true }).click()
  await expect(confirm).toBeEnabled()
  await page.getByLabel('关闭依据', { exact: true }).fill('现场核查恢复并独立验收')
  await confirm.click()
  await expect(page.getByText('出现新观测，需重新核查')).toBeVisible()
  await expect(page.getByLabel('关闭依据', { exact: true })).toHaveValue('现场核查恢复并独立验收')
  await expect(confirm).toBeDisabled()
  expect(writes).toBe(1)
})

test('AC-06: event detail failure keeps filters, and recovered payload is escaped and credential fields are hidden', async ({
  page,
}) => {
  await login(page)
  const event = {
    eventId: 'event-fixture',
    deviceId: 'device-fixture',
    deviceName: '入口摄像机',
    assetCode: 'IPC-UI',
    eventType: 'HEARTBEAT',
    processingStatus: 'APPLIED',
    receivedAt: new Date().toISOString(),
    occurredAt: new Date(Date.now() - 1000).toISOString(),
  }
  let fail = true
  await page.route('**/api/v1/events?*', (r) =>
    r.fulfill({ json: { code: 'OK', data: { items: [event], total: 1, page: 1, size: 20 } } }),
  )
  await page.route('**/api/v1/events/event-fixture', (r) =>
    fail
      ? r.fulfill({ status: 503, json: { code: 'UNAVAILABLE', message: '详情暂不可用' } })
      : r.fulfill({
          json: {
            code: 'OK',
            data: {
              ...event,
              payload: {
                deviceSecret: 'do-not-display-this-secret',
                nested: { token: 'do-not-display-this-token' },
                note: '<img src=x onerror=alert(1)>',
              },
            },
          },
        }),
  )
  await page.goto('/events?eventType=HEARTBEAT')
  await page.getByRole('button', { name: '详情', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('详情暂不可用')
  await expect(page).toHaveURL(/eventType=HEARTBEAT/)
  fail = false
  await page.getByRole('button', { name: '详情', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('不代表确认故障根因')
  await dialog.getByText('技术定位信息与原始载荷').click()
  await expect(dialog).toContainText('<img src=x onerror=alert(1)>')
  await expect(dialog.locator('img')).toHaveCount(0)
  await expect(dialog).not.toContainText('do-not-display-this-secret')
  await expect(dialog).not.toContainText('do-not-display-this-token')
})

test('AC-09-2: incident priority override needs a reason and local due time reaches validation as UTC', async ({
  browser,
}) => {
  const context = await browser.newContext({
    baseURL: process.env.CAPYIOT_BASE_URL ?? 'http://127.0.0.1:8088',
    timezoneId: 'Asia/Shanghai',
  })
  const page = await context.newPage()
  try {
    await login(page)
    await page.route('**/api/v1/incidents/timezone-incident', (r) =>
      r.fulfill({
        json: {
          code: 'OK',
          data: {
            incidentId: 'timezone-incident',
            incidentNo: 'INC-TZ',
            title: '设备核查',
            priority: 'P2',
            status: 'OPEN',
            anomalyLinks: [{ deviceId: 'timezone-device' }],
          },
        },
      }),
    )
    await page.route('**/api/v1/devices/timezone-device', (r) =>
      r.fulfill({
        json: {
          code: 'OK',
          data: {
            deviceId: 'timezone-device',
            assetCode: 'IPC-TZ',
            name: '时区核查设备',
            assetStatus: 'IN_SERVICE',
          },
        },
      }),
    )
    let validated: Record<string, unknown> | undefined
    await page.route('**/api/v1/workorders/validate', async (r) => {
      validated = r.request().postDataJSON()
      await r.fulfill({
        status: 400,
        json: { code: 'VALIDATION_FIXTURE_STOP', message: '离线校验到此停止，未创建工单' },
      })
    })
    await page.goto('/workorders?incidentId=timezone-incident')
    await page
      .getByRole('combobox', { name: '主设备', exact: true })
      .selectOption('timezone-device')
    await page.getByRole('button', { name: '填写维修要求' }).click()
    await page.getByLabel('预期结果', { exact: true }).fill('按设备事实核查')
    await page.getByRole('combobox', { name: '优先级', exact: true }).selectOption('P1')
    const reason = page.getByLabel('覆盖故障优先级的原因', { exact: true })
    await expect(reason).toHaveAttribute('required', '')
    await page.getByRole('button', { name: '核对最终内容' }).click()
    await expect(reason).toBeVisible()
    await reason.fill('现场影响范围扩大，人工确认提级')
    await page.getByLabel('计划完成时间（可选）', { exact: true }).fill('2026-12-01T10:30')
    await page.getByRole('button', { name: '核对最终内容' }).click()
    await page.getByRole('button', { name: '确认创建正式工单' }).click()
    await expect(page.getByRole('dialog').getByRole('alert')).toContainText('未创建工单')
    expect(validated?.dueAt).toBe('2026-12-01T02:30:00.000Z')
    expect(validated?.priorityReason).toBe('现场影响范围扩大，人工确认提级')
    expect(validated?.deviceItems).toEqual([
      {
        deviceId: 'timezone-device',
        deviceRole: 'MAIN',
        issueDescription: '核查并处置关联故障：INC-TZ',
      },
    ])
  } finally {
    await context.close()
  }
})
