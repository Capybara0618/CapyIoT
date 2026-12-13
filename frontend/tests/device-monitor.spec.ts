import { expect, test, type Page } from '@playwright/test'
const stamp = '2026-11-30T01:00:00Z'
function device(id: string, name: string, type = 'IPC', areaId = 'AREA-1') {
  return {
    deviceId: id,
    name,
    assetCode: 'ASSET-' + id,
    deviceType: type,
    areaId,
    areaName: areaId === 'AREA-1' ? '入口区域' : '办公楼',
    assetStatus: 'IN_SERVICE',
    connectivityStatus: 'ONLINE',
    healthStatus: 'HEALTHY',
    healthAvailability: 'AVAILABLE',
    dataFreshness: 'FRESH',
    lastHeartbeatReceivedAt: stamp,
    lastBusinessDataReceivedAt: stamp,
    version: 1,
    managedSource: 'SIMULATOR',
    networkDependencies: [] as unknown[],
  }
}
async function fixture(page: Page, readonly = false, taskMode: 'empty' | 'assigned' | null = null) {
  const state = {
    nodes: [
      device('sw', '入口交换机', 'SWITCH'),
      device('ipc', '入口摄像机'),
      device('nvr', '孤立录像机', 'NVR'),
      device('office', '办公摄像机', 'IPC', 'AREA-2'),
    ],
    extraRelations: [] as {
      relationId: string
      relationType: string
      sourceDeviceId: string
      targetDeviceId: string
      version: number
    }[],
    fail: false,
    summaryFail: false,
    expirySeconds: 20,
    requests: [] as string[],
    writes: [] as string[],
    heldArea: false,
    release: undefined as (() => void) | undefined,
  }
  if (taskMode === 'empty') state.nodes = []
  const user = {
    userId: 'monitor-user',
    loginName: taskMode ? 'repairer' : 'supervisor',
    displayName: '运维主管',
    authorizationVersion: 1,
    roleCodes: [taskMode ? 'REPAIR_TECH' : 'OPS_SUPERVISOR'],
    permissionCodes: [
      'device.read',
      'topology.read',
      'incident.read',
      'workorder.read',
      'event.read',
      ...(taskMode ? ['agent.use'] : []),
      ...(readonly || taskMode ? [] : ['device.manage', 'topology.manage']),
    ],
    scopeSummaries: [
      {
        grantId: 'g',
        roleCode: taskMode ? 'REPAIR_TECH' : 'OPS_SUPERVISOR',
        scopeType: taskMode ? 'ASSIGNED_TO_ME' : 'PARK',
        parkId: 'CAMPUS-A',
        rootAreaIds: [],
        assignmentRelation: taskMode ? 'REPAIRER' : null,
      },
    ],
  }
  await page.route('**/api/v1/**', async (route) => {
    const req = route.request(),
      url = new URL(req.url()),
      path = url.pathname.replace('/api/v1', '')
    const ok = (data: unknown) => route.fulfill({ json: { code: 'OK', data } })
    if (path === '/auth/login')
      return ok({
        accessToken: 'offline-fixture',
        expiresAt: new Date(Date.now() + 3600000).toISOString(),
        user,
      })
    if (req.method() !== 'GET') {
      state.writes.push(path)
      return route.fulfill({ status: 400, json: { code: 'STOP', message: '不允许测试写入' } })
    }
    if (path === '/auth/me') return ok(user)
    if (path === '/health') return ok({ status: 'UP' })
    state.requests.push(url.pathname + url.search)
    if (path === '/areas')
      return ok([
        {
          areaId: 'BUILDING',
          parentAreaId: null,
          areaType: 'BUILDING',
          name: '办公楼',
          areaCode: 'B',
        },
        {
          areaId: 'FLOOR',
          parentAreaId: 'BUILDING',
          areaType: 'FLOOR',
          name: '一层',
          areaCode: 'F',
        },
        {
          areaId: 'AREA-1',
          parentAreaId: 'FLOOR',
          areaType: 'AREA',
          name: '入口区域',
          areaCode: 'A1',
        },
        {
          areaId: 'AREA-2',
          parentAreaId: 'BUILDING',
          areaType: 'AREA',
          name: '办公区域',
          areaCode: 'A2',
        },
      ])
    if (path === '/devices/summary')
      return state.summaryFail
        ? route.fulfill({ status: 503, json: { code: 'UNAVAILABLE', message: '设备统计暂不可用' } })
        : ok(
            taskMode
              ? {
                  total: state.nodes.length,
                  online: state.nodes.length,
                  offline: 0,
                  unknown: 0,
                  abnormal: 0,
                }
              : { total: 124, online: 120, offline: 3, unknown: 1, abnormal: 2, healthUnknown: 4 },
          )
    if (path === '/topology/monitor') {
      if (state.fail)
        return route.fulfill({
          status: 503,
          json: { code: 'UNAVAILABLE', message: '监控源暂不可用' },
        })
      if (url.searchParams.get('areaId') === 'AREA-1' && state.heldArea)
        await new Promise<void>((resolve) => {
          state.release = resolve
        })
      const keyword = url.searchParams.get('keyword'),
        type = url.searchParams.get('deviceType'),
        area = url.searchParams.get('areaId'),
        status = url.searchParams.get('connectivityStatus'),
        pageNo = Number(url.searchParams.get('page') ?? 1)
      let nodes =
        keyword === '101'
          ? [device('device-101', '第101台摄像机')]
          : state.nodes.map((d) => ({ ...d }))
      if (area) nodes = nodes.filter((d) => d.areaId === area)
      if (type) nodes = nodes.filter((d) => d.deviceType === type)
      if (status) nodes = nodes.filter((d) => d.connectivityStatus === status)
      if (pageNo === 2 && !keyword) nodes = [device('device-101', '第101台摄像机')]
      const ids = nodes.map((d) => d.deviceId),
        relations = [
          {
            relationId: 'network',
            relationType: 'NETWORK',
            sourceDeviceId: 'sw',
            targetDeviceId: 'ipc',
            version: 1,
          },
          {
            relationId: 'video',
            relationType: 'VIDEO',
            sourceDeviceId: 'nvr',
            targetDeviceId: 'ipc',
            version: 1,
          },
          ...state.extraRelations,
        ].filter((r) => ids.includes(r.sourceDeviceId) && ids.includes(r.targetDeviceId))
      return route.fulfill({
        headers: {
          'X-CapyIoT-Valid-Until': new Date(Date.now() + state.expirySeconds * 1000).toISOString(),
        },
        json: {
          code: 'OK',
          data: {
            nodes,
            relations,
            total:
              url.searchParams.has('overview') || keyword || area || type || status
                ? nodes.length
                : 124,
            page: pageNo,
            size: Number(url.searchParams.get('size') ?? 40),
            asOf: new Date().toISOString(),
            relationCoverage: url.searchParams.has('overview')
              ? 'OVERVIEW'
              : url.searchParams.has('deviceId')
                ? 'CONTEXT'
                : 'PAGE_ONLY',
            relationsTruncated: false,
          },
        },
      })
    }
    if (path.startsWith('/devices/'))
      return ok(
        state.nodes.find((d) => d.deviceId === path.split('/').at(-1)) ??
          device('device-101', '第101台摄像机'),
      )
    if (path === '/devices')
      return ok({ items: state.nodes, total: state.nodes.length, page: 1, size: 20 })
    if (path === '/topology/context')
      return ok({
        nodes: state.nodes,
        relations: [],
        asOf: new Date().toISOString(),
        completeness: 'COMPLETE',
      })
    if (
      path === '/issues' ||
      path === '/incidents' ||
      path === '/workorders' ||
      path.includes('/status-history')
    )
      return ok({ items: [], total: 0, page: 1, size: 20 })
    return ok([])
  })
  await page.goto('/login')
  await page.getByLabel('账号', { exact: true }).fill('supervisor')
  await page.getByLabel('密码', { exact: true }).fill('offline-fixture')
  await page.getByRole('button', { name: '进入工作台' }).click()
  await expect(page).toHaveURL(/dashboard$/)
  await page.goto('/devices')
  if (taskMode === 'empty')
    await expect(page.getByRole('heading', { name: '暂无分派设备', exact: true })).toBeVisible()
  else await expect(page.locator('.monitor-node')).toHaveCount(4)
  return state
}
test('窄屏拓扑和列表可收起筛选，打开详情后可回到原操作', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await fixture(page)
  const filters = page.getByRole('button', { name: '搜索与筛选' })
  await expect
    .poll(() =>
      page
        .locator('.monitor-node')
        .first()
        .evaluate((node) => node.getBoundingClientRect().width / (node as HTMLElement).offsetWidth),
    )
    .toBeGreaterThanOrEqual(0.99)
  await expect(filters).toHaveAttribute('aria-expanded', 'false')
  await expect(page.locator('.monitor-navigator')).toBeHidden()
  expect(await page.locator('.monitor-graph').evaluate((el) => el.clientWidth)).toBeGreaterThan(300)
  const toggle = page.getByRole('switch', { name: '自动更新设备状态' })
  expect(await toggle.evaluate((el) => el.clientWidth > el.clientHeight)).toBe(true)
  await filters.click()
  await expect(page.getByLabel('搜索设备')).toBeVisible()
  await page.getByRole('button', { name: '收起筛选' }).click()
  await page.getByRole('button', { name: '列表', exact: true }).click()
  const list = page.locator('.monitor-list-wrap')
  await expect(list).toBeVisible()
  expect(await list.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  const detail = list.getByRole('button', { name: '详情' }).first()
  await detail.click()
  const close = page.getByRole('button', { name: '关闭设备详情' })
  await expect(close).toBeFocused()
  await expect(list).toBeHidden()
  await expect(close).toBeInViewport()
  await close.click()
  await expect(detail).toBeFocused()
  await expect(list).toBeVisible()
})

test('physical camera shows access and video evidence separately and hides expired success', async ({
  page,
}) => {
  await fixture(page)
  let old = false
  await page.route('**/api/v1/devices/ipc', async (route) =>
    route.fulfill({
      json: {
        code: 'OK',
        data: {
          ...device('ipc', '入口摄像机'),
          managedSource: 'HIKVISION',
          cameraConnection: { collectorId: 'camera-local', enabled: true, version: 1 },
          cameraObservation: {
            collectorId: 'camera-local',
            deviceAccess: 'AVAILABLE',
            streamStatus: 'AUTH_FAILED',
            monitoringStatus: 'RUNNING',
            checkedAt: new Date(Date.now() - (old ? 61000 : 0)).toISOString(),
            receivedAt: new Date().toISOString(),
            model: 'fixture-camera',
            firmware: 'fixture-1',
          },
        },
      },
    }),
  )
  await page.locator('.monitor-node').filter({ hasText: '入口摄像机' }).click()
  const panel = page.getByRole('region', { name: '真实摄像头采集' })
  await expect(panel).toContainText('可访问')
  await expect(panel).toContainText('取流认证失败')
  await expect(panel).toContainText('请核对取流账号和预览权限')
  await expect(page.locator('.monitor-node').filter({ hasText: '入口摄像机' })).toContainText(
    '取流认证失败',
  )

  await expect(page.locator('.monitor-inspector')).not.toContainText('已监测项正常')
  await expect(panel).not.toContainText('已收到视频数据')
  await expect(panel).not.toContainText('fixture-camera')
  const columns = await panel
    .locator('dl')
    .evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(/\s+/).length)
  expect(columns).toBe(1)
  const labelFits = await panel
    .locator('dt')
    .evaluateAll((labels) => labels.every((el) => el.scrollWidth <= el.clientWidth + 1))
  expect(labelFits).toBe(true)
  await page.getByRole('button', { name: '关闭设备详情' }).click()
  old = true
  await page.locator('.monitor-node').filter({ hasText: '入口摄像机' }).click()
  await expect(panel).toContainText('监测中断')
  await expect(panel).toContainText('录像状态未核验')
  await expect(panel).not.toContainText('取流认证失败')
  await expect(panel.getByText('状态待核实', { exact: true })).toHaveCount(2)
})

test('physical camera binding form keeps camera passwords out of web configuration', async ({
  page,
}) => {
  await fixture(page)
  let requestBody: Record<string, unknown> | undefined
  await page.route('**/api/v1/devices/ipc/camera-connection', async (route) => {
    requestBody = route.request().postDataJSON() as Record<string, unknown>
    await route.fulfill({ json: { code: 'OK', data: { deviceId: 'ipc', version: 2 } } })
  })
  await page.goto('/devices/manage?id=ipc')
  await page.getByRole('button', { name: '真实摄像头接入', exact: true }).click()
  await page.getByLabel('采集器编号', { exact: true }).fill('camera-local')
  await page.getByLabel('实机序列号', { exact: true }).fill('SERIAL-FIXTURE')
  await page.getByLabel('启用真实采集', { exact: true }).check()
  await page.getByRole('button', { name: '保存接入配置', exact: true }).click()
  await expect.poll(() => requestBody).toBeDefined()
  expect(requestBody).toEqual({
    collectorId: 'camera-local',
    expectedSerial: 'SERIAL-FIXTURE',
    enabled: true,
    expectedVersion: 1,
  })
  await expect(page.locator('input[type="password"]')).toHaveCount(0)
})

test('merged monitor renders region hierarchy, isolated devices, status nodes and a nonmodal inspector', async ({
  page,
}) => {
  const state = await fixture(page)
  await expect(page.getByRole('heading', { name: '设备监控', exact: true })).toBeVisible()
  await expect(
    page
      .getByRole('complementary', { name: '主导航' })
      .getByRole('link', { name: '设备拓扑', exact: true }),
  ).toHaveCount(0)
  await expect(page.getByRole('navigation', { name: '楼栋楼层与区域' })).toContainText('一层')
  await expect(page.locator('.monitor-node').filter({ hasText: '孤立录像机' })).toBeVisible()
  await page.locator('.monitor-node').filter({ hasText: '入口摄像机' }).click()
  const inspector = page.getByRole('complementary', { name: '设备详情' })
  await expect(inspector).toContainText('入口摄像机')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await inspector.getByRole('button', { name: '关闭设备详情' }).click()
  await expect(inspector).toHaveCount(0)
  expect(state.writes).toEqual([])
})
test('area, server-side search, pagination and list selection use the same scoped monitor', async ({
  page,
}) => {
  const state = await fixture(page)
  await page
    .getByRole('navigation', { name: '楼栋楼层与区域' })
    .getByRole('button', { name: '入口区域', exact: true })
    .click()
  await expect(page.locator('.monitor-node')).toHaveCount(3)
  expect(
    state.requests.some((p) => p.includes('areaId=AREA-1') && p.includes('parkId=CAMPUS-A')),
  ).toBe(true)
  await page
    .getByRole('navigation', { name: '楼栋楼层与区域' })
    .getByRole('button', { name: '全部授权区域' })
    .click()
  await page.getByRole('button', { name: '列表', exact: true }).click()
  await page
    .getByRole('navigation', { name: '设备监控分页' })
    .getByRole('button', { name: '下一页', exact: true })
    .click()
  await expect(page.locator('.monitor-list')).toContainText('第101台摄像机')
  await page.getByRole('button', { name: '拓扑', exact: true }).click()
  await page.getByLabel('搜索设备', { exact: true }).fill('101')
  await page.getByRole('button', { name: '查询设备' }).click()
  await expect(page.locator('.monitor-node')).toHaveCount(1)
  expect(state.requests.some((p) => p.includes('keyword=101') && p.includes('page=1'))).toBe(true)
  await page.getByRole('button', { name: '列表', exact: true }).click()
  await expect(page.locator('.monitor-list')).toContainText('第101台摄像机')
  await page.getByRole('button', { name: '详情', exact: true }).click()
  await expect(page.getByRole('complementary', { name: '设备详情' })).toContainText('第101台摄像机')
})
test('relationship filters display actual registered edges without inferred connections', async ({
  page,
}) => {
  await fixture(page)
  await expect(page.locator('.vue-flow__edge')).toHaveCount(1)
  await page
    .getByRole('group', { name: '关系类型' })
    .getByRole('button', { name: '供电', exact: true })
    .click()
  await expect(page.locator('.vue-flow__edge')).toHaveCount(0)
  await expect(page.locator('.monitor-node')).toHaveCount(4)
  await page
    .getByRole('group', { name: '关系类型' })
    .getByRole('button', { name: '视频', exact: true })
    .click()
  await expect(page.locator('.vue-flow__edge')).toHaveCount(1)
})
test('real response changes trigger status emphasis while heartbeat alone does not fabricate an incident', async ({
  page,
}) => {
  const state = await fixture(page)
  state.nodes[1]!.connectivityStatus = 'OFFLINE'
  state.nodes[0]!.lastHeartbeatReceivedAt = '2026-11-30T01:00:05Z'
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.locator('.monitor-node.offline')).toContainText('入口摄像机')
  await expect(page.getByRole('region', { name: '本页最近观测变化' })).toContainText('在线 → 离线')
  expect(state.writes).toEqual([])
})
test('automatic updates pause in hidden tabs and resume with an immediate scoped read', async ({
  page,
}) => {
  const state = await fixture(page)
  await expect
    .poll(() => state.requests.filter((p) => p.startsWith('/api/v1/topology/monitor')).length, {
      timeout: 8000,
    })
    .toBeGreaterThanOrEqual(2)
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: true })
    document.dispatchEvent(new Event('visibilitychange'))
  })
  const before = state.requests.length
  await page.waitForTimeout(5500)
  expect(state.requests.length).toBe(before)
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: false })
    document.dispatchEvent(new Event('visibilitychange'))
  })
  await expect.poll(() => state.requests.length).toBeGreaterThan(before)
})
test('refresh preserves a manually zoomed viewport and selected device', async ({ page }) => {
  const state = await fixture(page)
  await page.locator('.monitor-node').filter({ hasText: '入口摄像机' }).click()
  await page.locator('.vue-flow__controls-zoomin').click()
  const viewport = page.locator('.vue-flow__viewport')
  const before = await viewport.getAttribute('style')
  state.nodes[0]!.lastHeartbeatReceivedAt = '2026-11-30T01:00:05Z'
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.getByRole('button', { name: '刷新', exact: true })).toBeEnabled()
  expect(await viewport.getAttribute('style')).toBe(before)
  await expect(page.getByRole('complementary', { name: '设备详情' })).toContainText('入口摄像机')
})
test('failed updates stop the live indicator and hard-expired snapshots disappear', async ({
  page,
}) => {
  const state = await fixture(page)
  await page.getByRole('switch', { name: '自动更新设备状态' }).click()
  state.expirySeconds = 1
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.getByRole('button', { name: '刷新', exact: true })).toBeEnabled()
  state.fail = true
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.getByText('监控源暂不可用')).toBeVisible()
  await expect(page.locator('.monitor-sync-dot.live')).toHaveCount(0)
  await expect(page.locator('.monitor-node')).toHaveCount(0, { timeout: 3000 })
  expect(state.writes).toEqual([])
})
test('late area responses cannot replace a more recent area selection', async ({ page }) => {
  const state = await fixture(page)
  state.heldArea = true
  const tree = page.getByRole('navigation', { name: '楼栋楼层与区域' })
  await tree.getByRole('button', { name: '入口区域', exact: true }).click()
  await expect.poll(() => typeof state.release).toBe('function')
  await tree.getByRole('button', { name: '办公区域', exact: true }).click()
  await expect(page.locator('.monitor-node')).toHaveCount(1)
  await expect(page.locator('.monitor-node')).toContainText('办公摄像机')
  state.release!()
  await expect(page.locator('.monitor-node')).toContainText('办公摄像机')
})
test('old topology links open a device context and asset maintenance remains permission gated', async ({
  page,
}) => {
  await fixture(page, true)
  await page.goto('/topology?deviceId=ipc')
  await expect(page).toHaveURL(/\/devices\?.*context=true/)
  await expect(page.getByRole('complementary', { name: '设备详情' })).toContainText('入口摄像机')
  await expect(page.getByRole('button', { name: '登记设备', exact: true })).toHaveCount(0)
  await expect(page.getByRole('link', { name: '关系与点位维护' })).toHaveCount(0)
  await page.getByRole('button', { name: '设备资料', exact: true }).click()
  await expect(page).toHaveURL(/\/devices\/manage\?id=ipc/)
  await expect(page.getByRole('dialog')).toContainText('入口摄像机')
  await expect(page.getByRole('button', { name: '更换设备密钥', exact: true })).toHaveCount(0)
})
test('layout terminates on cyclic relations and preserves all nodes; state diff ignores unavailable health', async ({
  page,
}) => {
  await page.goto('/login')
  const result = await page.evaluate(async () => {
    const { monitorPositions, changedDevices } = await import(
      /* @vite-ignore */ String('/src/deviceMonitor.ts')
    )
    const nodes = [
      {
        deviceId: 'a',
        name: 'a',
        connectivityStatus: 'ONLINE',
        healthStatus: 'HEALTHY',
        healthAvailability: 'AVAILABLE',
      },
      { deviceId: 'b', name: 'b', connectivityStatus: 'UNKNOWN' },
    ]
    const edges = [
      { sourceDeviceId: 'a', targetDeviceId: 'b' },
      { sourceDeviceId: 'b', targetDeviceId: 'a' },
    ]
    return {
      positions: [...monitorPositions(nodes, edges).values()],
      changes: changedDevices(
        nodes,
        [{ ...nodes[0], healthStatus: 'UNKNOWN', healthAvailability: 'UNAVAILABLE' }, nodes[1]],
        new Date().toISOString(),
      ),
    }
  })
  expect(result.positions).toHaveLength(2)
  expect(result.positions[0]).not.toEqual(result.positions[1])
  expect(result.changes).toEqual([])
})

test('park overview shows every device by default and optional region folding preserves every node', async ({
  page,
}) => {
  const state = await fixture(page)
  for (let i = 0; i < 20; i++)
    state.nodes.push(device('many-' + i, '区域设备 ' + i, 'IPC', 'AREA-1'))
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.locator('.monitor-node')).toHaveCount(24)
  await expect(page.locator('.monitor-area-node')).toHaveCount(0)
  await page.getByRole('checkbox', { name: '区域折叠' }).check()
  await expect(page.locator('.monitor-area-node')).toHaveCount(2)
  await expect(page.locator('.monitor-node')).toHaveCount(0)
  await page.locator('.monitor-area-node').filter({ hasText: '入口区域' }).click()
  await expect(page.locator('.monitor-node')).toHaveCount(23)
  await expect(page.locator('.monitor-area-node')).toHaveCount(0)
  expect(state.writes).toEqual([])
})

test('network layout keeps sibling cameras together regardless of random registration IDs', async ({
  page,
}) => {
  await fixture(page)
  const result = await page.evaluate(async () => {
    const { monitorLayout } = await import(/* @vite-ignore */ String('/src/deviceMonitor.ts'))
    const nodes = [
      ['root', 'CORE', 'SWITCH'],
      ['z-gate', 'GATE-SW', 'SWITCH'],
      ['a-office', 'OFFICE-SW', 'SWITCH'],
      ['b-nvr', 'NVR', 'NVR'],
      ['a-ipc', 'GATE-IPC1', 'IPC'],
      ['z-ipc', 'GATE-IPC2', 'IPC'],
      ['b-ipc', 'OFFICE-IPC1', 'IPC'],
      ['y-ipc', 'OFFICE-IPC2', 'IPC'],
      ['c-ipc', 'OFFICE-IPC3', 'IPC'],
    ].map(([deviceId, assetCode, deviceType]) => ({
      deviceId,
      assetCode,
      deviceType,
      name: assetCode,
    }))
    const parents = ['root', 'root', 'root', 'z-gate', 'z-gate', 'a-office', 'a-office', 'a-office']
    const edges = nodes
      .slice(1)
      .map((n, i) => ({ sourceDeviceId: parents[i], targetDeviceId: n.deviceId }))
    const layout = monitorLayout(nodes, edges)
    return Object.fromEntries(layout.positions)
  })
  expect(Math.max(result['a-ipc'].x, result['z-ipc'].x)).toBeLessThan(
    Math.min(result['b-ipc'].x, result['y-ipc'].x, result['c-ipc'].x),
  )
  expect(result['z-gate'].x).toBeLessThan(result['a-office'].x)
  expect(result['a-office'].x).toBeLessThan(result['b-nvr'].x)
  expect(result['z-gate'].x).toBe((result['a-ipc'].x + result['z-ipc'].x) / 2)
  expect(result['a-office'].x).toBe((result['b-ipc'].x + result['c-ipc'].x) / 2)
  expect(result['a-ipc'].y - result['z-gate'].y).toBeGreaterThanOrEqual(160)
})

test('branch relations use one cubic curve and distinct source anchors, including after switching relation kinds', async ({
  page,
}) => {
  const state = await fixture(page)
  state.extraRelations.push(
    {
      relationId: 'network-office',
      relationType: 'NETWORK',
      sourceDeviceId: 'sw',
      targetDeviceId: 'office',
      version: 1,
    },
    {
      relationId: 'network-nvr',
      relationType: 'NETWORK',
      sourceDeviceId: 'sw',
      targetDeviceId: 'nvr',
      version: 1,
    },
  )
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  const paths = page.locator('.monitor-relation .vue-flow__edge-path')
  await expect(paths).toHaveCount(3)
  const starts = async () =>
    paths.evaluateAll((els) =>
      els.map((el) => {
        const path = el.getAttribute('d')!
        return {
          commands: path.match(/[a-z]/gi),
          start: path
            .match(/^M\s*([-\d.]+)[,\s]+([-\d.]+)/)
            ?.slice(1)
            .join(','),
        }
      }),
    )
  await expect.poll(async () => new Set((await starts()).map((p) => p.start)).size).toBe(3)
  for (const p of await starts()) expect(p.commands).toEqual(['M', 'C'])
  await page
    .getByRole('group', { name: '关系类型' })
    .getByRole('button', { name: '视频', exact: true })
    .click()
  await expect(paths).toHaveCount(1)
  for (const p of await starts()) expect(p.commands).toEqual(['M', 'C'])
  await page
    .getByRole('group', { name: '关系类型' })
    .getByRole('button', { name: '网络', exact: true })
    .click()
  await expect(paths).toHaveCount(3)
  await expect.poll(async () => new Set((await starts()).map((p) => p.start)).size).toBe(3)
  expect(state.writes).toEqual([])
})

test('opening the desktop inspector keeps the graph in view and lays out fields as one column', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await fixture(page)
  await page.locator('.monitor-node').filter({ hasText: '入口摄像机' }).click()
  const inspector = page.getByRole('complementary', { name: '设备详情' })
  await expect(inspector).toContainText('入口摄像机')
  expect(
    await inspector
      .locator('.monitor-device-fields')
      .evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(/\s+/).length),
  ).toBe(1)
  await expect
    .poll(async () => {
      const canvas = (await page.locator('.monitor-graph').boundingBox())!
      const boxes = await page.locator('.monitor-node').evaluateAll((nodes) =>
        nodes.map((n) => {
          const b = n.getBoundingClientRect()
          return { x: b.x, y: b.y, right: b.right, bottom: b.bottom }
        }),
      )
      return boxes.every(
        (b) =>
          b.x >= canvas.x - 1 &&
          b.right <= canvas.x + canvas.width + 1 &&
          b.y >= canvas.y - 1 &&
          b.bottom <= canvas.y + canvas.height + 1,
      )
    })
    .toBe(true)
  const icon = await page.locator('.vue-flow__controls-zoomin svg').boundingBox()
  expect(icon!.width).toBeGreaterThan(10)
  const legend = await page.locator('.monitor-legend').boundingBox()
  const graph = await page.locator('.monitor-graph').boundingBox()
  expect(legend!.y + legend!.height).toBeLessThanOrEqual(graph!.y + graph!.height)
})

test('healthy nodes and registered healthy links run continuously, faults and stale data never run', async ({
  page,
}) => {
  const state = await fixture(page)
  await expect(page.locator('.monitor-node.node-running')).toHaveCount(4)
  await expect(page.locator('.monitor-relation-flow')).toHaveCount(1)
  expect(
    await page
      .locator('.monitor-node-beacon')
      .first()
      .evaluate((el) => getComputedStyle(el, '::after').animationName),
  ).toBe('monitor-running-ring')
  expect(
    await page
      .locator('.monitor-relation-flow')
      .evaluate((el) => getComputedStyle(el).animationName),
  ).toBe('monitor-relation-flow')
  expect(
    await page
      .locator('.monitor-relation .vue-flow__edge-path')
      .evaluate((el) => getComputedStyle(el).stroke),
  ).toBe('rgb(142, 186, 162)')
  expect(
    await page.evaluate(
      () => document.getAnimations().filter((a) => a.playState === 'running').length,
    ),
  ).toBeGreaterThan(4)
  const healthy = page.locator('.monitor-node').filter({ hasText: '入口摄像机' })
  expect(
    await healthy.evaluate((el) => getComputedStyle(el).getPropertyValue('--node-color').trim()),
  ).toBe('#087457')
  state.nodes[1]!.healthStatus = 'FAULT'
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(healthy).toHaveClass(/tone-fault/)
  await expect(healthy).not.toHaveClass(/node-running/)
  await expect(page.locator('.monitor-relation-flow')).toHaveCount(0)
  expect(
    await healthy.evaluate((el) => getComputedStyle(el).getPropertyValue('--node-color').trim()),
  ).toBe('#a02e32')
  state.nodes[0]!.healthAvailability = 'UNAVAILABLE'
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.locator('.monitor-node.tone-unknown')).toContainText('入口交换机')
  await page.getByRole('switch', { name: '自动更新设备状态' }).click()
  await expect(page.locator('.monitor-node.node-running')).toHaveCount(0)
  expect(state.writes).toEqual([])
})

test('visual motion respects user preference, hidden tabs and failed synchronization', async ({
  page,
}) => {
  const state = await fixture(page)
  await page.getByRole('button', { name: '状态动效 开', exact: true }).click()
  await expect(page.locator('.monitor-node.node-running')).toHaveCount(0)
  await page.getByRole('button', { name: '状态动效 关', exact: true }).click()
  await expect(page.locator('.monitor-node.node-running')).toHaveCount(4)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  const beacon = page.locator('.monitor-node-beacon').first()
  expect(await beacon.evaluate((el) => getComputedStyle(el, '::after').animationName)).toBe('none')
  expect(
    await page
      .locator('.monitor-relation-flow')
      .evaluate((el) => getComputedStyle(el).animationName),
  ).toBe('none')
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: true })
    document.dispatchEvent(new Event('visibilitychange'))
  })
  await expect(page.locator('.monitor-node.node-running')).toHaveCount(0)
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: false })
    document.dispatchEvent(new Event('visibilitychange'))
  })
  await expect(page.locator('.monitor-node.node-running')).toHaveCount(4)
  state.fail = true
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.getByText('监控源暂不可用')).toBeVisible()
  await expect(page.locator('.monitor-node.node-running')).toHaveCount(0)
  await expect(page.locator('.monitor-relation-flow')).toHaveCount(0)
})

test('维修人员没有分派设备时展示任务空状态，读取失败不能解释为未派单', async ({ page }) => {
  const state = await fixture(page, true, 'empty')
  await expect(page.locator('.sidebar nav a')).toContainText([
    '运维工作台',
    '我的维修',
    '任务设备',
    'AI 运维助手',
  ])
  await expect(page.getByRole('heading', { name: '任务设备', exact: true })).toBeVisible()
  await expect(page.locator('.task-devices-empty')).toContainText('接到维修任务后')
  await expect(page.locator('.monitor-metrics, .monitor-workspace')).toHaveCount(0)
  await expect(page.getByRole('link', { name: '查看我的维修', exact: true })).toHaveAttribute(
    'href',
    '/workorders',
  )
  state.summaryFail = true
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await expect(page.locator('.read-state.warning')).toContainText('设备统计暂不可用')
  await expect(page.getByRole('heading', { name: '暂无分派设备', exact: true })).toHaveCount(0)
  expect(state.writes).toEqual([])
})

test('维修任务设备保留状态与详情，筛选无结果可恢复且不冒充未派单', async ({ page }) => {
  await fixture(page, true, 'assigned')
  await expect(page.getByRole('region', { name: '我的任务设备概况' })).toBeVisible()
  await expect(page.locator('.monitor-metric-scope')).toHaveText('我的维修任务')
  await page.getByRole('button', { name: '离线', exact: false }).first().click()
  await expect(page.getByText('暂无匹配的任务设备', { exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: '暂无分派设备', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: '清除筛选', exact: true }).click()
  await expect(page.locator('.monitor-node')).toHaveCount(4)
  await page.locator('.monitor-node').filter({ hasText: '入口摄像机' }).click()
  await expect(page.getByRole('complementary', { name: '设备详情' })).toContainText('入口区域')
  await expect(page.getByRole('button', { name: '登记设备', exact: true })).toHaveCount(0)
})

async function physicalPreviewFixture(page: Page, expired = false) {
  const state = await fixture(page)
  state.nodes.find((d) => d.deviceId === 'ipc')!.managedSource = 'HIKVISION'
  await page.route('**/api/v1/devices/ipc', (route) =>
    route.fulfill({
      json: {
        code: 'OK',
        data: {
          ...device('ipc', '实机测试摄像头'),
          managedSource: 'HIKVISION',
          cameraConnection: { enabled: true, collectorId: 'camera-local' },
          cameraObservation: {
            collectorId: 'camera-local',
            deviceAccess: 'AVAILABLE',
            streamStatus: expired ? 'AVAILABLE' : 'AUTH_FAILED',
            monitoringStatus: 'RUNNING',
            checkedAt: new Date(Date.now() - (expired ? 61000 : 0)).toISOString(),
          },
        },
      },
    }),
  )
  await page.locator('.monitor-node').filter({ hasText: '入口摄像机' }).click()
}
test('实时视频嵌入监控页面，按需播放并可返回拓扑', async ({ page }) => {
  await physicalPreviewFixture(page)
  let requests = 0
  await page.route('**/api/v1/devices/ipc/live-preview', (route) => {
    requests++
    return route.fulfill({
      status: 409,
      json: { code: 'LIVE_PREVIEW_DISABLED', message: '设备预览已停用' },
    })
  })
  await page.getByRole('button', { name: '查看实时视频', exact: true }).click()
  await expect(page.getByRole('region', { name: '园区摄像机实时视频' })).toBeVisible()
  await expect(page.locator('.monitor-video-device')).toContainText('海康实机')
  await expect(page.locator('.monitor-camera-item[aria-pressed="true"]')).toContainText('海康实机')
  const observation = page.getByRole('region', { name: '真实摄像头采集' })
  await expect(observation).toContainText('可访问')
  await expect(observation).toContainText('取流认证失败')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(requests).toBe(0)
  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(page.locator('.live-dialog')).toContainText('设备预览已停用')
  await expect(page.locator('.live-dialog')).not.toContainText('不保存录像')
  await expect(observation).toContainText('取流认证失败')
  await page.getByRole('link', { name: '查看拓扑', exact: true }).click()
  await expect(page.locator('.live-dialog')).toHaveCount(0)
  await expect(page.locator('.monitor-node')).toHaveCount(4)
  expect(requests).toBe(1)
})

test('窄屏视频页隐藏过期采集结果，保留独立预览与设备筛选', async ({ page }) => {
  await physicalPreviewFixture(page, true)
  await page.getByRole('button', { name: '查看实时视频', exact: true }).click()
  await page.setViewportSize({ width: 390, height: 844 })
  const section = page.getByRole('region', { name: '园区摄像机实时视频' })
  const observation = section.getByRole('region', { name: '真实摄像头采集' })
  await expect(observation).toContainText('监测中断')
  await expect(observation.getByText('状态待核实', { exact: true })).toHaveCount(2)
  await expect(observation).not.toContainText('已收到视频数据')
  await expect(section.getByRole('button', { name: '播放', exact: true })).toBeVisible()
  expect(
    await section.evaluate(
      (el) =>
        el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().right <= innerWidth + 1,
    ),
  ).toBe(true)
  const search = page.getByRole('textbox', { name: '搜索设备' })
  await expect(search).toBeHidden()
  await page.getByRole('button', { name: '搜索与筛选' }).click()
  await expect(search).toBeVisible()
  await page.getByRole('button', { name: '收起筛选' }).click()
  await expect(search).toBeHidden()
})

test('离开视频视图取消未完成请求，切换账号释放播放器', async ({ page }) => {
  await physicalPreviewFixture(page)
  await page.route('**/api/v1/devices/ipc/live-preview', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 500))
    await route
      .fulfill({
        json: { code: 'OK', data: { streamPath: '/live/ipc/index.m3u8', recording: false } },
      })
      .catch(() => {})
  })
  let mediaRequests = 0
  await page.route('**/live/**', (route) => {
    mediaRequests++
    return route.abort()
  })
  await page.getByRole('button', { name: '查看实时视频', exact: true }).click()
  await page.getByRole('button', { name: '播放', exact: true }).click()
  await page.getByRole('button', { name: '拓扑', exact: true }).click()
  await page.waitForTimeout(700)
  expect(mediaRequests).toBe(0)
  await page.getByRole('button', { name: '查看实时视频', exact: true }).click()
  await page.getByRole('button', { name: '播放', exact: true }).click()
  await page.evaluate(() => window.dispatchEvent(new Event('capyiot:session-changed')))
  await page.waitForTimeout(700)
  expect(mediaRequests).toBe(0)
})

test('模拟摄像机保留状态与园区关系，不伪造视频流', async ({ page }) => {
  const state = await fixture(page)
  await page.getByRole('button', { name: '实时视频', exact: true }).click()
  await expect(page.locator('.monitor-video-device')).toContainText('模拟设备')
  await expect(page.getByText('模拟摄像机不提供实时画面')).toBeVisible()
  await expect(page.locator('.monitor-video-placeholder')).toContainText(
    '模拟器上报的心跳和状态数据',
  )
  await expect(page.getByRole('region', { name: '真实摄像头采集' })).toHaveCount(0)
  await expect(page.locator('.live-dialog')).toHaveCount(0)
  await page.getByRole('button', { name: '办公摄像机', exact: false }).click()
  await expect(page.locator('.monitor-video-device')).toContainText('办公摄像机')
  expect(state.requests.filter((path) => path.includes('live-preview'))).toEqual([])
  expect(state.writes).toEqual([])
})

test('实机采集未启用时说明原因，不提供无效的播放操作', async ({ page }) => {
  const state = await fixture(page)
  Object.assign(
    state.nodes.find((d) => d.deviceId === 'ipc')!,
    {
      managedSource: 'HIKVISION',
      cameraConnection: { enabled: false, collectorId: 'camera-local' },
    },
  )
  await page.getByRole('button', { name: '实时视频', exact: true }).click()
  await expect(page.locator('.monitor-video-device')).toContainText('海康实机')
  await expect(page.getByText('采集未启用，暂时无法预览')).toBeVisible()
  await expect(page.locator('.live-dialog')).toHaveCount(0)
  expect(state.requests.filter((path) => path.includes('live-preview'))).toEqual([])
})

test('来源缺失时不推断实机或模拟设备，不请求预览', async ({ page }) => {
  const state = await fixture(page)
  state.nodes.find((d) => d.deviceId === 'ipc')!.managedSource = ''
  await page.getByRole('button', { name: '实时视频', exact: true }).click()
  await expect(page.locator('.monitor-video-device')).toContainText('来源待核实')
  await expect(page.getByText('尚未确认视频来源')).toBeVisible()
  await expect(page.locator('.live-dialog, .camera-observation')).toHaveCount(0)
  expect(state.requests.filter((path) => path.includes('live-preview'))).toEqual([])
})

test('监控总览区分连接与健康未知，切换视频不把园区统计改成摄像机数量', async ({ page }) => {
  await fixture(page)
  await page.getByRole('button', { name: '实时视频', exact: true }).click()
  await expect(page.locator('.monitor-camera-item')).toHaveCount(2)
  const metrics = page.getByRole('region', { name: '当前园区设备概况' })
  await expect(metrics).toContainText(/设备总数\s*124/)
  await expect(metrics).toContainText(/连接未知\s*1/)
  await expect(metrics).toContainText(/监测异常\s*2/)
  await expect(metrics).toContainText(/健康待核实\s*4/)
})

test('周期刷新不重置视频视图或触发额外播放', async ({ page }) => {
  await physicalPreviewFixture(page)
  let requests = 0
  await page.route('**/api/v1/devices/ipc/live-preview', (route) => {
    requests++
    return route.fulfill({
      status: 409,
      json: { code: 'LIVE_PREVIEW_DISABLED', message: '设备预览已停用' },
    })
  })
  await page.getByRole('button', { name: '查看实时视频', exact: true }).click()
  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(page.locator('.live-dialog')).toContainText('设备预览已停用')
  await page.waitForTimeout(12000)
  await expect(page.locator('.live-dialog')).toContainText('设备预览已停用')
  expect(requests).toBe(1)
})

test('实时视频明确只查看摄像机，返回拓扑保留原设备类型筛选', async ({ page }) => {
  await fixture(page)
  await page.getByRole('combobox', { name: '设备类型', exact: true }).selectOption('SWITCH')
  await expect(page.locator('.monitor-node')).toHaveCount(1)
  await page.getByRole('button', { name: '实时视频', exact: true }).click()
  await expect(page.getByRole('combobox', { name: '设备类型', exact: true })).toBeDisabled()
  await expect(page.getByRole('combobox', { name: '设备类型', exact: true })).toHaveValue('IPC')
  await expect(page.locator('.monitor-camera-item')).toHaveCount(2)
  await page.getByRole('button', { name: '拓扑', exact: true }).click()
  await expect(page.getByRole('combobox', { name: '设备类型', exact: true })).toHaveValue('SWITCH')
  await expect(page.locator('.monitor-node')).toHaveCount(1)
})

for (const width of [1600, 1280, 1024]) {
  test(`视频页面在 ${width} 宽度下保留操作间距且没有重复说明`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 })
    await physicalPreviewFixture(page)
    await page.getByRole('button', { name: '查看实时视频', exact: true }).click()
    const section = page.getByRole('region', { name: '园区摄像机实时视频' })
    await expect(section).toBeVisible()
    await expect(section).not.toContainText('不保存录像')
    await expect(section).not.toContainText('不影响后台设备检测')
    await expect(section).not.toContainText('模拟设备提供状态与故障场景')
    const layout = await section.evaluate((el) => {
      const links = [...el.querySelectorAll('nav a')].map((link) => link.getBoundingClientRect())
      const video = el.querySelector('.live-stage')!.getBoundingClientRect()
      return {
        overflow: document.documentElement.scrollWidth - innerWidth,
        actionsAboveVideo: links.every((link) => link.bottom <= video.top - 8),
        linksSeparated: links.every(
          (link, i) =>
            i === 0 || link.top > links[i - 1]!.bottom || link.left >= links[i - 1]!.right + 8,
        ),
      }
    })
    expect(layout.overflow).toBeLessThanOrEqual(1)
    expect(layout.actionsAboveVideo).toBe(true)
    expect(layout.linksSeparated).toBe(true)
  })
}
