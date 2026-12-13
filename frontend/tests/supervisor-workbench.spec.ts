import { expect, test, type Page } from '@playwright/test'

function incident(n: number, priority = 'P2') {
  return {
    issueKey: 'incident:incident-' + n,
    sourceType: 'incident',
    sourceId: 'incident-' + n,
    title: '交换机及下联设备通信异常',
    priority,
    nativeStatus: 'PENDING_REVIEW',
    stage: 'TODO',
    openedAt: '2026-11-30T01:00:00Z',
    version: 1,
    affectedCount: 1,
    currentCondition: 'ABNORMAL',
    devices: [{ deviceId: 'switch-' + n, name: '门岗交换机 ' + n, areaPath: '入口门岗' }],
    nextAction: 'ARRANGE_REPAIR',
  }
}
function order(n: number, status = 'OPEN') {
  return {
    workOrderId: String(n),
    workOrderNo: `WO-${n}`,
    title: `入口设备维修 ${n}`,
    priority: 'P1',
    status,
    createdAt: '2026-11-30T02:00:00Z',
    deviceItems: [
      {
        deviceId: 'ipc',
        deviceRole: 'MAIN',
        deviceNameSnapshot: '入口摄像机',
        assetCodeSnapshot: 'IPC-01',
      },
    ],
  }
}
async function fixture(page: Page, options: { empty?: boolean; operator?: boolean } = {}) {
  const state = {
    overviewFailure: false,
    dispatchFailure: false,
    requests: [] as string[],
    holdPriority: false,
    release: undefined as (() => void) | undefined,
    writes: [] as string[],
  }
  const user = {
    userId: 'fixture-supervisor',
    loginName: 'supervisor',
    displayName: '运维主管',
    roleCodes: ['OPS_SUPERVISOR'],
    authorizationVersion: 1,
    permissionCodes: [
      'device.read',
      'incident.read',
      'workorder.read',
      ...(options.operator
        ? []
        : ['workorder.create', 'workorder.assign', 'incident.review', 'incident.close']),
    ],
    scopeSummaries: [
      {
        grantId: 'fixture-grant',
        roleCode: 'OPS_SUPERVISOR',
        scopeType: 'PARK',
        parkId: 'CAMPUS-A',
        rootAreaIds: [],
        assignmentRelation: null,
      },
    ],
  }
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname.replace('/api/v1', '')
    const ok = (data: unknown) => route.fulfill({ json: { code: 'OK', data } })
    const fail = (message: string) =>
      route.fulfill({ status: 503, json: { code: 'DEPENDENCY_DOWN', message } })
    if (path === '/auth/login')
      return ok({
        accessToken: 'offline-ui-fixture',
        expiresAt: new Date(Date.now() + 3600000).toISOString(),
        user,
      })
    if (request.method() !== 'GET') {
      state.writes.push(path)
      return fail('Unexpected write')
    }
    if (path === '/auth/me') return ok(user)
    if (path === '/health') return ok({ status: 'UP' })
    state.requests.push(url.pathname + url.search)
    if (path === '/devices/summary')
      return state.overviewFailure
        ? fail('概览暂不可用')
        : ok({
            total: 29,
            online: 4,
            offline: 21,
            unknown: 4,
            stale: 0,
            abnormal: 10,
            inService: 27,
            registered: 1,
            outOfService: 1,
          })
    if (path.startsWith('/devices/'))
      return ok({
        deviceId: path.split('/').at(-1),
        name: `门岗交换机 ${path.split('-').at(-1)}`,
        areaName: '入口门岗',
      })
    if (path === '/issues' || path === '/workorders') {
      const status =
          url.searchParams.get('stage') === 'WAITING_CONFIRM'
            ? 'PENDING_CLOSE'
            : url.searchParams.get('stage') === 'TODO'
              ? 'PENDING_REVIEW'
              : url.searchParams.get('status'),
        priority = url.searchParams.get('priority')
      if (path === '/workorders' && status === 'OPEN' && state.dispatchFailure)
        return fail('派工列表暂不可用')
      if (path === '/issues' && status === 'PENDING_REVIEW' && priority && state.holdPriority)
        await new Promise<void>((resolve) => {
          state.release = resolve
        })
      const all = options.empty
        ? []
        : path === '/issues'
          ? status === 'PENDING_CLOSE'
            ? []
            : priority === 'P1'
              ? [incident(99, 'P1')]
              : Array.from({ length: 8 }, (_, i) => incident(i + 1))
          : status === 'VERIFYING'
            ? Array.from({ length: 4 }, (_, i) => order(i + 10, 'VERIFYING'))
            : [order(1)]
      return ok({
        items: all.slice(0, Number(url.searchParams.get('size') ?? 20)),
        total: all.length,
        page: 1,
        size: Number(url.searchParams.get('size') ?? 20),
      })
    }
    return ok([])
  })
  await page.goto('/login')
  await page.getByLabel('账号', { exact: true }).fill('supervisor')
  await page.getByLabel('密码', { exact: true }).fill('offline-fixture')
  await page.getByRole('button', { name: '进入工作台' }).click()
  await expect(page).toHaveURL(/\/dashboard$/)
  await expect(page.getByRole('button', { name: '刷新概览' })).toBeEnabled()
  return state
}

test('first screen bounds task and progress previews and distinguishes identical incident titles', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const state = await fixture(page)
  await expect(page.locator('.wb-overview')).toContainText('台设备')
  await expect(page.locator('.wb-task-title').first()).toContainText('门岗交换机 1')
  await expect(page.locator('.wb-overview')).toContainText('在役 27 · 待投用 1 · 停用 1')
  await expect(page.locator('.wb-task-list > li')).toHaveCount(4)
  await expect(page.locator('.wb-progress-list > li')).toHaveCount(2)
  await expect(page.locator('.wb-task-list')).toContainText('入口门岗')
  await expect(page.locator('.wb-task-list')).toContainText('门岗交换机 1')
  await expect(page.locator('.wb-task-list')).toContainText('入口门岗')
  await expect(page.locator('.workbench-counters, .queue-panel')).toHaveCount(0)
  const progress = await page.locator('.wb-progress').boundingBox()
  expect(progress!.y + progress!.height).toBeLessThanOrEqual(900)
  expect(state.writes).toEqual([])
})

test('priority filtering queries the server and can find an urgent record outside the recent preview', async ({
  page,
}) => {
  const state = await fixture(page)
  await page.getByLabel('待办优先级', { exact: true }).selectOption('P1')
  await expect(page.locator('.wb-task-list')).toContainText('门岗交换机 99')
  await expect(page.locator('.wb-task-list > li')).toHaveCount(1)
  expect(state.requests.some((p) => p.includes('priority=P1') && p.includes('stage=TODO'))).toBe(
    true,
  )
  await expect(page.getByRole('link', { name: '查看全部待处理异常', exact: true })).toHaveAttribute(
    'href',
    /priority=P1/,
  )
  await expect(page.locator('.wb-progress').getByRole('button')).toHaveCount(0)
  expect(state.writes).toEqual([])
})

test('overview and queue failures remain independent and a failed tab can be retried', async ({
  page,
}) => {
  const state = await fixture(page)
  state.overviewFailure = true
  state.dispatchFailure = true
  await page.getByRole('button', { name: '刷新概览' }).click()
  await expect(page.locator('.wb-overview').getByRole('status')).toContainText('概览暂不可用')
  await expect(page.locator('.wb-task-list > li')).toHaveCount(4)
  await page.getByRole('tab', { name: /待派工/ }).click()
  await expect(page.getByRole('tabpanel').getByRole('status')).toContainText('派工列表暂不可用')
  state.dispatchFailure = false
  await page.getByRole('tabpanel').getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.getByRole('tabpanel')).toContainText('入口摄像机')
  await expect(page.getByRole('tabpanel')).not.toContainText('派工列表暂不可用')
})

test('概览按剩余有效期提前续读，慢响应不能延长旧数据的硬过期时间', async ({ page }) => {
  await page.clock.install()
  const state = await fixture(page)
  const clock = await page.evaluate(() => Date.now())
  await page.clock.pauseAt(new Date(clock + 1000))
  const overview = page.locator('.wb-device-total strong')
  const queueReads = () => state.requests.filter((path) => path.includes('/issues?')).length
  let requests = 0
  let release!: () => void
  const pending = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.route('**/api/v1/devices/summary*', async (route) => {
    const index = ++requests
    if (index === 2) await pending
    const validUntil = new Date(clock + (index === 1 ? 11000 : 26000)).toISOString()
    await route.fulfill({
      headers: { 'X-CapyIoT-Valid-Until': validUntil },
      json: {
        code: 'OK',
        data: {
          total: 29 + index,
          online: 25 + index,
          offline: 3,
          unknown: 1,
          stale: 0,
          abnormal: 0,
        },
      },
    })
  })
  await page.getByRole('button', { name: '刷新概览' }).click()
  await expect(overview).toHaveText('30')
  await expect(page.getByRole('button', { name: '刷新概览' })).toBeEnabled()
  const initialQueueReads = queueReads()
  await page.clock.fastForward(8000)
  await expect.poll(() => requests).toBe(2)
  await expect(overview).toHaveText('30')
  await expect(page.locator('.wb-overview .read-skeleton')).toHaveCount(0)
  await page.clock.fastForward(2500)
  await expect(overview).toHaveCount(0)
  await expect(page.locator('.wb-task-list > li')).toHaveCount(4)
  expect(queueReads()).toBe(initialQueueReads)
  release()
  await expect(overview).toHaveText('31')
  expect(requests).toBe(2)
})

test('empty queues collapse into one neutral state and observer roles have no dispatch or creation actions', async ({
  page,
}) => {
  await fixture(page, { empty: true, operator: true })
  await expect(page.locator('.wb-empty')).toHaveCount(1)
  await expect(page.locator('.wb-progress-empty')).toBeVisible()
  await expect(page.getByRole('tab')).toHaveCount(4)
  await expect(page.getByRole('heading', { name: '需要我处理', exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: '创建维修工单', exact: true })).toHaveCount(0)
  await page.getByRole('tab', { name: /待派工/ }).click()
  await expect(page.locator('.wb-empty')).toContainText('暂无待派工')
})

test('keyboard tabs and narrow screens preserve all task controls without horizontal overflow', async ({
  page,
}) => {
  await fixture(page)
  await page.getByRole('tab', { name: /待处理异常/ }).focus()
  await page.keyboard.press('End')
  await expect(page.getByRole('tab', { name: /待确认结果/ })).toBeFocused()
  await expect(page.getByRole('tab', { name: /待确认结果/ })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await page.keyboard.press('Home')
  for (const width of [1600, 1440, 1280, 1024, 390, 360]) {
    await page.setViewportSize({ width, height: 900 })
    const priority = page.getByLabel('待办优先级', { exact: true })
    await expect(priority).toBeVisible()
    const filter = (await priority.boundingBox())!
    const first = (await page.getByRole('tab', { name: /待处理异常/ }).boundingBox())!
    expect(Math.abs(first.y - filter.y)).toBeLessThan(5)
    expect(first.x + first.width).toBeLessThan(filter.x)
    if (width >= 1280)
      await expect(page.getByRole('tab', { name: /待确认结果/ })).toBeInViewport({ ratio: 0.99 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
  await page.keyboard.press('End')
  await expect(page.getByRole('tab', { name: /待确认结果/ })).toBeInViewport({ ratio: 0.99 })
  await expect(page.getByLabel('待办优先级', { exact: true })).toBeInViewport()
})

test('late priority results cannot replace the newly selected task group', async ({ page }) => {
  const state = await fixture(page)
  state.holdPriority = true
  await page.getByLabel('待办优先级', { exact: true }).selectOption('P1')
  await expect.poll(() => typeof state.release).toBe('function')
  await page.getByRole('tab', { name: /待派工/ }).click()
  await expect(page.getByRole('tabpanel')).toContainText('WO-1')
  state.release!()
  await expect(page.getByRole('tabpanel')).not.toContainText('门岗交换机 99')
  await expect(page.getByRole('tabpanel')).toContainText('WO-1')
})

test('the workbench creation shortcut opens an unsubmitted work order form', async ({ page }) => {
  const state = await fixture(page)
  await page.getByRole('link', { name: '创建维修工单', exact: true }).click()
  await expect(page).toHaveURL(
    (url) => url.pathname === '/workorders' && url.searchParams.get('create') === 'true',
  )
  await expect(page.getByRole('dialog', { name: '安排维修', exact: true })).toBeVisible()
  expect(state.writes).toEqual([])
})
