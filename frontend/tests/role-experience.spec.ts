import { expect, test, type Page } from '@playwright/test'
import { resolve } from 'node:path'
import type { DeviceItem } from '../src/video'
const definitions = {
  supervisor: {
    roles: ['OPS_SUPERVISOR'],
    name: '运维主管',
    permissions: [
      'device.read',
      'topology.read',
      'event.read',
      'anomaly.read',
      'incident.read',
      'workorder.read',
      'workorder.create',
      'workorder.assign',
      'workorder.reassign',
      'workorder.acceptance.pass',
      'workorder.acceptance.reject',
      'incident.review',
      'incident.close',
      'agent.use',
      'agent.draft.confirm',
      'platform.audit.read',
    ],
  },
  repairer: {
    roles: ['REPAIR_TECH'],
    name: '维修人员',
    permissions: [
      'device.read',
      'topology.read',
      'event.read',
      'anomaly.read',
      'incident.read',
      'workorder.read',
      'agent.use',
      'workorder.repair.accept',
      'workorder.repair.start',
      'workorder.repair.record',
      'workorder.repair.submit',
    ],
  },
  admin: {
    roles: ['SYS_ADMIN'],
    name: '平台管理员',
    permissions: [
      'platform.user.read',
      'platform.user.manage',
      'platform.grant.assign',
      'platform.grant.revoke',
      'platform.audit.read',
    ],
  },
}
type Role = keyof typeof definitions
async function fixture(page: Page, role: Role, mixed = false) {
  const def = definitions[role]
  const user = {
    userId: role,
    loginName: role,
    displayName: def.name,
    authorizationVersion: 1,
    roleCodes: [...def.roles, ...(mixed ? ['SYS_ADMIN'] : [])],
    permissionCodes: [
      ...new Set([...def.permissions, ...(mixed ? definitions.admin.permissions : [])]),
    ],
    scopeSummaries: [
      {
        grantId: 'g-' + role,
        roleCode: def.roles[0],
        scopeType: role === 'admin' ? 'NONE' : role === 'repairer' ? 'ASSIGNED_TO_ME' : 'PARK',
        parkId: role === 'admin' ? null : 'CAMPUS-A',
        rootAreaIds: [],
        assignmentRelation: role === 'repairer' ? 'REPAIRER' : null,
      },
    ],
  }
  await page.addInitScript((user) => {
    const saved = {
      accessToken: 'fixture',
      expiresAt: new Date(Date.now() + 600000).toISOString(),
      user,
    }
    sessionStorage.setItem('capyiot.token', saved.accessToken)
    sessionStorage.setItem('capyiot.session', JSON.stringify(saved))
  }, user)
  const requests: URL[] = [],
    writes: { path: string; body: unknown }[] = []
  const users = [
    {
      userId: 'u1',
      loginName: 'zhang',
      displayName: '张明',
      status: 'ACTIVE',
      version: 1,
      grants: [
        {
          grantId: 'g1',
          roleCode: 'REPAIR_TECH',
          scopeType: 'ASSIGNED_TO_ME',
          parkId: 'CAMPUS-A',
          rootAreaIds: [],
          assignmentRelation: 'REPAIRER',
        },
      ],
    },
    {
      userId: 'u2',
      loginName: 'li',
      displayName: '李工',
      status: 'DISABLED',
      version: 2,
      grants: [],
    },
  ]
  const state = {
    failedReads: false,
    logoutFails: false,
    orderStatus: 'VERIFYING',
    orderDevices: [] as DeviceItem[],
    deviceFailure: false,
    assignedRepairerId: 'other',
    designatedAcceptorId: role,
  }
  await page.route('**/api/v1/**', async (route) => {
    const req = route.request(),
      url = new URL(req.url()),
      path = url.pathname.replace('/api/v1', '')
    const ok = (data: unknown) => route.fulfill({ json: { code: 'OK', data } })
    if (req.method() === 'GET') requests.push(url)
    if (path === '/auth/me') return ok(user)
    if (path === '/health') return ok({ status: 'UP' })
    if (path === '/auth/logout')
      return state.logoutFails
        ? route.fulfill({ status: 503, json: { code: 'UNAVAILABLE', message: '服务暂不可用' } })
        : ok({ revoked: true })
    if (req.method() !== 'GET') {
      writes.push({ path, body: req.postDataJSON() })
      if (path === '/users') {
        const body = req.postDataJSON()
        users.push({ userId: 'u3', ...body, status: 'ACTIVE', version: 0, grants: [] })
      }
      return ok({ created: true })
    }
    if (path === '/users')
      return state.failedReads
        ? route.fulfill({ status: 503, json: { code: 'UNAVAILABLE', message: '账号列表暂不可用' } })
        : ok(users)
    if (path.startsWith('/users/')) return ok(users.find((u) => u.userId === path.split('/')[2]))
    if (path === '/workorders') {
      if (state.failedReads)
        return route.fulfill({
          status: 503,
          json: { code: 'UNAVAILABLE', message: '工单暂不可用' },
        })
      const status = url.searchParams.get('status') || 'OPEN'
      const order = {
        workOrderId: '1',
        workOrderNo: 'WO-001',
        title: '入口交换机检修',
        sourceType: 'INCIDENT',
        incidentId: 'i1',
        priority: 'P2',
        status,
        version: 1,
        description: '检查通信',
        expectedResult: '恢复正常',
        assignedRepairerId: role === 'repairer' ? role : 'other',
        designatedAcceptorId: role === 'supervisor' ? role : 'other',
        workCycleNo: 1,
        createdAt: '2026-12-01T01:00:00Z',
        deviceItems: [
          {
            deviceId: 'd1',
            deviceRole: 'MAIN',
            deviceNameSnapshot: '入口交换机',
            assetCodeSnapshot: 'SW-001',
          },
        ],
        repairRecords: [],
        acceptanceRecords: [],
        statusHistory: [],
      }
      return ok({ items: [order], total: 1, page: 1, size: 20 })
    }
    if (path === '/workorder-assignees')
      return ok([
        { userId: 'repairer', displayName: '维修张工', roleCode: 'REPAIR_TECH' },
        { userId: 'supervisor', displayName: '当前主管', roleCode: 'OPS_SUPERVISOR' },
        { userId: 'supervisor2', displayName: '另一位主管', roleCode: 'OPS_SUPERVISOR' },
      ])
    if (path === '/workorders/1')
      return ok({
        workOrderId: '1',
        workOrderNo: 'WO-001',
        title: '入口交换机检修',
        status: state.orderStatus,
        version: 1,
        description: '检查通信',
        expectedResult: '恢复正常',
        assignedRepairerId: state.assignedRepairerId,
        designatedAcceptorId: state.designatedAcceptorId,
        workCycleNo: 1,
        deviceItems: state.orderDevices,
        repairRecords: [],
        acceptanceRecords: [],
        statusHistory: [],
      })
    if (path.startsWith('/devices/') && path !== '/devices/summary')
      return state.deviceFailure
        ? route.fulfill({ status: 503, json: { code: 'UNAVAILABLE', message: '设备状态暂不可用' } })
        : ok({
            deviceId: path.split('/').at(-1),
            name: '入口交换机',
            areaName: '办公楼一层机房',
            connectivityStatus: 'OFFLINE',
            healthAvailability: 'AVAILABLE',
            healthStatus: 'FAULT',
          })
    if (path === '/issues' && url.searchParams.has('deviceId'))
      return ok({
        items: [{ issueKey: 'anomaly:a1', title: '设备通信中断' }],
        total: 1,
        page: 1,
        size: 2,
      })
    if (path === '/devices/summary')
      return ok({
        total: 9,
        online: 9,
        offline: 0,
        unknown: 0,
        stale: 0,
        abnormal: 0,
        healthAvailability: 'AVAILABLE',
      })
    if (path === '/issues' || path === '/audit-records')
      return ok({ items: [], total: 0, page: 1, size: 20 })
    return ok([])
  })
  await page.goto('/dashboard')
  await expect(page.getByRole('button', { name: '账号菜单', exact: true })).toBeVisible()
  return { requests, writes, state }
}
const nav: Record<Role, string[]> = {
  supervisor: ['运维工作台', '设备监控', '异常处理', '维修工单', 'AI 运维助手'],
  repairer: ['运维工作台', '我的维修', '任务设备', 'AI 运维助手'],
  admin: ['平台工作台', '账号与授权', '系统可观测中心'],
}
for (const role of Object.keys(definitions) as Role[]) {
  test(`${role} 的导航和账号菜单符合角色，四种桌面宽度布局正常`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 1000 })
    const { writes } = await fixture(page, role)
    await expect(page.locator('.sidebar nav a')).toHaveText(nav[role])
    const trigger = page.getByRole('button', { name: '账号菜单', exact: true })
    for (const width of [1600, 1440, 1280, 1024]) {
      await page.setViewportSize({ width, height: 1000 })
      await trigger.click()
      const menu = page.getByRole('menu', { name: '账号菜单' })
      await expect(menu.getByRole('menuitem', { name: '账号信息', exact: true })).toBeFocused()
      const bounds = await menu.boundingBox()
      expect(bounds!.x).toBeGreaterThanOrEqual(0)
      expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width)
      if (width === 1440 && process.env.CAPYIOT_SCREENSHOT_DIR)
        await page.screenshot({
          path: resolve(process.env.CAPYIOT_SCREENSHOT_DIR, role + '-account.png'),
        })
      await page.keyboard.press('End')
      await expect(menu.getByRole('menuitem', { name: '退出登录' })).toBeFocused()
      await page.keyboard.press('Escape')
      await expect(menu).toHaveCount(0)
      await expect(trigger).toBeFocused()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    }
    await trigger.click()
    await page.locator('main').click({ position: { x: 4, y: 4 } })
    await expect(page.getByRole('menu')).toHaveCount(0)
    await trigger.click()
    await page.getByRole('menuitem', { name: '账号信息', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '账号信息' })
    await expect(dialog).toContainText(definitions[role].name)
    await expect(dialog).toContainText(
      role === 'admin' ? '平台管理' : role === 'repairer' ? '本人分派任务' : '整个园区',
    )
    await dialog.getByRole('button', { name: '关闭详情' }).click()
    if (role === 'admin')
      await expect(page.getByRole('link', { name: '查看异常', exact: true })).toHaveCount(0)
    expect(writes).toEqual([])
  })
}
for (const role of ['repairer'] as const) {
  test(`${role} 的工作台和工单明确查询本人任务，隐藏无权操作`, async ({ page }) => {
    const { requests } = await fixture(page, role)
    await expect(
      page.getByRole('heading', {
        name: '我的维修工作台',
        exact: true,
      }),
    ).toBeVisible()
    await expect(page.locator('.personal-desk-tasks li')).toHaveCount(1)
    const reads = requests.filter((url) => url.pathname.endsWith('/workorders'))
    expect(reads.length).toBeGreaterThan(0)
    expect(reads.every((url) => url.searchParams.get('assignedRepairerId') === role)).toBe(true)
    expect(
      requests.some(
        (url) => url.pathname.endsWith('/issues') || url.pathname.endsWith('/devices/summary'),
      ),
    ).toBe(false)
    await page.getByRole('link', { name: '我的维修', exact: true }).click()
    await expect(page.locator('.queue-table tbody tr')).toHaveCount(1)
    const latest = requests.filter((url) => url.pathname.endsWith('/workorders')).at(-1)!
    expect(latest.searchParams.get('status')).toBe('ASSIGNED')
    await expect(page.getByRole('button', { name: '创建维修工单' })).toHaveCount(0)
    await expect(page.getByRole('link', { name: '审阅草稿', exact: true })).toHaveCount(0)
    await expect(page.getByRole('button', { name: '待派修', exact: true })).toHaveCount(0)
    await page.getByRole('button', { name: /^全部任务/ }).click()
    await expect(page).toHaveURL(/view=all/)
    await page.reload()
    await expect(page.getByRole('button', { name: /^全部任务/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await page.getByLabel('更多工单状态').selectOption('VERIFYING')
    await expect
      .poll(() =>
        requests
          .filter((url) => url.pathname.endsWith('/workorders'))
          .at(-1)
          ?.searchParams.get('status'),
      )
      .toBe('VERIFYING')
    const verification = requests.filter((url) => url.pathname.endsWith('/workorders')).at(-1)!
    expect(verification.searchParams.get('assignedRepairerId')).toBe('repairer')
    expect(verification.searchParams.has('designatedAcceptorId')).toBe(false)
  })
}
test('本人待办读取失败显示未知，不伪造零任务', async ({ page }) => {
  const { state } = await fixture(page, 'repairer')
  await expect(page.locator('.personal-desk-tasks li')).toHaveCount(1)
  state.failedReads = true
  await page
    .locator('.personal-task-desk')
    .getByRole('button', { name: '刷新', exact: true })
    .click()
  await expect(page.locator('.read-state.warning')).toContainText('工单暂不可用')
})
test('管理员账号页搜索和新增复用既有命令，审计只保留入口', async ({ page }) => {
  const { writes, requests } = await fixture(page, 'admin')
  await page.locator('.sidebar').getByRole('link', { name: '账号与授权', exact: true }).click()
  await expect(page.locator('.queue-table tbody tr')).toHaveCount(2)
  await page.getByLabel('搜索账号或姓名').fill('张明')
  await expect(page.locator('.queue-table tbody tr')).toHaveCount(1)
  await page.getByRole('button', { name: '管理授权', exact: true }).click()
  await expect(page.getByRole('dialog')).toContainText('本人分派任务')
  await page.getByRole('button', { name: '关闭详情' }).click()
  expect(requests.some((url) => url.pathname.endsWith('/audit-records'))).toBe(false)
  await page.getByRole('button', { name: '新增账号', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '新增账号' })
  await dialog.getByLabel('登录名', { exact: true }).fill('new-user')
  await dialog.getByLabel('显示姓名').fill('新人员')
  await dialog.getByLabel('初始密码').fill('fixture123')
  expect(writes).toHaveLength(0)
  await dialog.getByRole('button', { name: '创建账号', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  expect(writes).toEqual([
    {
      path: '/users',
      body: { loginName: 'new-user', displayName: '新人员', password: 'fixture123' },
    },
  ])
  await page.getByLabel('搜索账号或姓名').fill('新人员')
  await expect(page.locator('.queue-table tbody tr')).toContainText('new-user')
})
test('退出服务不可用时仍清除本地凭据并回到登录', async ({ page }) => {
  const { state } = await fixture(page, 'supervisor')
  state.logoutFails = true
  await page.getByRole('button', { name: '账号菜单', exact: true }).click()
  await page.getByRole('menuitem', { name: '退出登录' }).click()
  await expect(page).toHaveURL(/\/login$/)
  expect(await page.evaluate(() => sessionStorage.getItem('capyiot.token'))).toBeNull()
})
test('主管与管理员双角色保留五个主入口，管理能力从账号菜单可达', async ({ page }) => {
  await fixture(page, 'supervisor', true)
  await expect(page.locator('.sidebar nav a')).toHaveText(nav.supervisor)
  await page.getByRole('button', { name: '账号菜单', exact: true }).click()
  await expect(page.getByRole('menuitem', { name: '账号与授权', exact: true })).toBeVisible()
  await page.getByRole('menuitem', { name: '账号与授权', exact: true }).click()
  await expect(page).toHaveURL(/\/administration$/)
  await expect(page.getByRole('menu')).toHaveCount(0)
})

test('主管待我验收只查询本人分派任务，仍可查看全部工单', async ({ page }) => {
  const { requests } = await fixture(page, 'supervisor')
  await expect(page.getByRole('tab', { name: /待我验收/ })).toBeVisible()
  await page.locator('.sidebar').getByRole('link', { name: '维修工单', exact: true }).click()
  await page.getByRole('button', { name: '待我验收', exact: true }).click()
  await expect
    .poll(() =>
      requests
        .filter((u) => u.pathname.endsWith('/workorders'))
        .at(-1)
        ?.searchParams.get('designatedAcceptorId'),
    )
    .toBe('supervisor')
  await page.getByRole('button', { name: '全部工单', exact: true }).click()
  await expect
    .poll(() =>
      requests
        .filter((u) => u.pathname.endsWith('/workorders'))
        .at(-1)
        ?.searchParams.get('designatedAcceptorId'),
    )
    .toBeNull()
})

test('账号授权只提供三个角色', async ({ page }) => {
  await fixture(page, 'admin')
  await page.locator('.sidebar').getByRole('link', { name: '账号与授权', exact: true }).click()
  await page.getByRole('button', { name: '管理授权', exact: true }).first().click()
  await page.getByRole('dialog').getByText('添加角色与数据范围', { exact: true }).click()
  const options = page.getByRole('dialog').getByLabel('角色', { exact: true }).locator('option')
  await expect(options).toHaveText(['平台管理员', '运维主管', '维修人员'])
})

test('派修默认当前合格主管，维修中可单独交接验收主管', async ({ page }) => {
  const { state, writes } = await fixture(page, 'supervisor')
  state.orderStatus = 'OPEN'
  state.designatedAcceptorId = '' as typeof state.designatedAcceptorId
  await page.goto('/workorders?id=1')
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: '安排 / 改派维修', exact: true }).click()
  await expect(dialog.getByRole('combobox', { name: '验收主管', exact: true })).toHaveValue(
    'supervisor',
  )
  await dialog.getByRole('combobox', { name: '维修人', exact: true }).selectOption('repairer')
  await dialog.getByRole('button', { name: '指派任务', exact: true }).click()
  await expect.poll(() => writes.at(-1)?.path).toBe('/workorders/1/assign')
  expect(writes.at(-1)?.body).toMatchObject({
    assignedRepairerId: 'repairer',
    designatedAcceptorId: 'supervisor',
    expectedVersion: 1,
  })
  state.orderStatus = 'IN_PROGRESS'
  state.assignedRepairerId = 'repairer'
  state.designatedAcceptorId = 'supervisor'
  await page.reload()
  await dialog.getByRole('button', { name: '调整验收主管', exact: true }).click()
  await dialog.getByRole('combobox', { name: '验收主管', exact: true }).selectOption('supervisor2')
  await dialog.getByLabel('交接原因').fill('主管轮班交接')
  await dialog.getByRole('button', { name: '确认交接', exact: true }).click()
  await expect.poll(() => writes.at(-1)?.path).toBe('/workorders/1/change-acceptor')
  expect(writes.at(-1)?.body).toEqual({
    designatedAcceptorId: 'supervisor2',
    reason: '主管轮班交接',
    expectedVersion: 1,
  })
})

test('维修工单直接显示设备位置状态和异常，读取失败保留明确提示', async ({ page }) => {
  const { state, requests, writes } = await fixture(page, 'repairer')
  state.orderDevices = [
    {
      deviceId: 'd1',
      deviceRole: 'MAIN',
      deviceNameSnapshot: '入口交换机',
      assetCodeSnapshot: 'SW-001',
      issueDescription: '设备通信中断',
    },
  ]
  await page.goto('/workorders?id=1')
  const device = page.getByRole('region', { name: '维修设备现状' })
  await expect(device).toContainText('办公楼一层机房')
  await expect(device).toContainText('离线')
  await expect(device.getByRole('link', { name: /设备通信中断/ })).toHaveAttribute(
    'href',
    '/alarms?issueKey=anomaly%3Aa1',
  )
  await expect(device.getByRole('link', { name: /查看设备详情/ })).toHaveAttribute(
    'href',
    '/devices?id=d1',
  )
  expect(
    requests.some((u) => u.pathname.endsWith('/issues') && u.searchParams.get('deviceId') === 'd1'),
  ).toBe(true)
  state.deviceFailure = true
  await device.getByRole('button', { name: '刷新设备状态', exact: true }).click()
  await expect(device.locator('.read-state.warning')).toContainText('设备状态暂不可用')
  expect(writes).toEqual([])
})

test('从任意设备进入建单只带入明确选择的设备，不绑定园区主摄像头', async ({ page }) => {
  const { writes } = await fixture(page, 'supervisor')
  await page.goto('/workorders?create=true&deviceId=other-ipc')
  const form = page.getByRole('dialog', { name: '安排维修' })
  await expect(form.getByRole('combobox', { name: '主设备', exact: true })).toHaveValue('other-ipc')
  await expect(form.getByRole('button', { name: '维修设备 · 已选 1 台' })).toBeVisible()
  await form.getByRole('button', { name: '移除设备 other-ipc', exact: true }).click()
  await expect(form.getByRole('combobox', { name: '主设备', exact: true })).toHaveValue('')
  expect(writes).toEqual([])
})

test('维修人员可从已分派真实摄像机核查取流结果并进入内嵌视频', async ({ page }) => {
  const { state } = await fixture(page, 'repairer')
  state.orderDevices = [
    {
      deviceId: 'real-ipc',
      deviceRole: 'MAIN',
      deviceNameSnapshot: '园区真实摄像机',
      assetCodeSnapshot: 'REAL-IPC',
      issueDescription: '取流异常',
    },
  ]
  await page.route('**/api/v1/devices/real-ipc', (route) =>
    route.fulfill({
      json: {
        code: 'OK',
        data: {
          deviceId: 'real-ipc',
          name: '园区真实摄像机',
          managedSource: 'HIKVISION',
          deviceType: 'IPC',
          assetStatus: 'IN_SERVICE',
          connectivityStatus: 'ONLINE',
          healthAvailability: 'AVAILABLE',
          healthStatus: 'HEALTHY',
          cameraConnection: { enabled: true },
          cameraObservation: {
            monitoringStatus: 'RUNNING',
            deviceAccess: 'AVAILABLE',
            streamStatus: 'AVAILABLE',
            checkedAt: new Date().toISOString(),
          },
        },
      },
    }),
  )
  await page.goto('/workorders?id=1')
  const status = page.getByRole('region', { name: '维修设备现状' })
  await expect(status).toContainText('运行检测')
  await expect(status).toContainText('已收到视频数据')
  await expect(status.getByRole('link', { name: '查看实时视频' })).toHaveAttribute(
    'href',
    '/devices?id=real-ipc&view=video',
  )
})

test('登录页支持暂停与恢复园区及标志动效，遵循系统减少动态效果设置', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.goto('/login')
  const animations = () =>
    page
      .locator('.campus-map .signal, .campus-map .heartbeat, .capy-mark .eyelid')
      .evaluateAll((elements) =>
        elements.flatMap((element) =>
          element.getAnimations().map((animation) => animation.playState),
        ),
      )
  await expect.poll(animations).toEqual(Array(8).fill('running'))
  await page.getByRole('button', { name: '暂停动画' }).click()
  await expect.poll(animations).toEqual(Array(8).fill('paused'))
  await page.getByRole('button', { name: '播放动画' }).click()
  await expect.poll(animations).toEqual(Array(8).fill('running'))
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect.poll(animations).toEqual([])
  await expect(page.getByRole('button', { name: '暂停动画' })).toBeHidden()
})

test('登录页自动适应系统透明度设置，不显示磨砂开关', async ({ page }) => {
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('Emulation.setEmulatedMedia', {
    features: [{ name: 'prefers-reduced-transparency', value: 'reduce' }],
  })
  await page.goto('/login')
  await expect(page.locator('.login-card')).toHaveCSS('backdrop-filter', 'none')
  await expect(page.getByRole('switch', { name: '磨砂玻璃' })).toHaveCount(0)
  await cdp.send('Emulation.setEmulatedMedia', {
    features: [{ name: 'prefers-reduced-transparency', value: 'no-preference' }],
  })
  await expect(page.locator('.login-card')).toHaveCSS('backdrop-filter', /blur/)
})

test('水豚镜头跟随登录表单焦点、请求和失败状态', async ({ page }) => {
  let release!: () => void
  const hold = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.route('**/auth/login', async (route) => {
    await hold
    await route.fulfill({ status: 401, json: { code: 'AUTH_FAILED', message: '账号或密码错误' } })
  })
  await page.goto('/login')
  const mark = page.locator('.login-brand .capy-mark')
  await page.getByLabel('账号', { exact: true }).fill('offline')
  await expect(mark).toHaveAttribute('data-state', 'account')
  const password = page.getByLabel('密码', { exact: true })
  await password.fill('fixture')
  await expect(mark).toHaveAttribute('data-state', 'password')
  await page.getByRole('button', { name: '进入工作台' }).click()
  try {
    await expect(mark).toHaveAttribute('data-state', 'pending')
  } finally {
    release()
  }
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(mark).toHaveAttribute('data-state', 'failed')
  await expect(password).toHaveValue('')
})
test('园区设备标记在桌面和移动布局中与连线对齐且无遮挡', async ({ page }) => {
  await page.goto('/login')
  await page.evaluate(async () => {
    await document.fonts.ready
  })
  for (const [width, height] of [
    [1920, 1080],
    [1440, 900],
    [1024, 768],
    [390, 844],
    [320, 700],
  ] as const) {
    await page.setViewportSize({ width, height })
    const pins = page.locator('.map-pin')
    await expect(pins).toHaveCount(4)
    const card = await page.locator(width > 850 ? '.login-card' : '.login-layout').boundingBox()
    for (const [i, pin] of (await pins.all()).entries()) {
      const box = (await pin.boundingBox())!
      const point = (await page.locator('.connections .heartbeat + circle').nth(i).boundingBox())!
      expect(Math.abs(box.x + box.width / 2 - point.x - point.width / 2)).toBeLessThan(1)
      expect(box.y).toBeGreaterThanOrEqual(0)
      expect(width > 850 ? box.x + box.width : box.y + box.height).toBeLessThan(
        width > 850 ? card!.x : card!.y,
      )
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
  }
})

test('手机横屏可直接登录且园区节点与品牌标题不重叠', async ({ page }) => {
  await page.goto('/login')
  await page.evaluate(async () => {
    await document.fonts.ready
  })
  for (const [width, height] of [
    [844, 390],
    [667, 375],
    [1024, 560],
  ] as const) {
    await page.setViewportSize({ width, height })
    await expect(page.getByRole('button', { name: '进入工作台' })).toBeInViewport({ ratio: 1 })
    const title = (await page.locator('.login-brand').boundingBox())!
    const hub = (await page.locator('.map-pin.hub').boundingBox())!
    expect(hub.y).toBeGreaterThan(title.y + title.height)
  }
})
