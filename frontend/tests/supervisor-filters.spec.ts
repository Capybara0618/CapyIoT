import { expect, test, type Page } from '@playwright/test'

async function fixture(page: Page) {
  const requests: URL[] = []
  const user = {
    userId: 'supervisor',
    loginName: 'supervisor',
    displayName: '运维主管',
    roleCodes: ['OPS_SUPERVISOR'],
    authorizationVersion: 1,
    permissionCodes: ['device.read', 'anomaly.read', 'incident.read', 'workorder.read'],
    scopeSummaries: [
      {
        grantId: 'g',
        roleCode: 'OPS_SUPERVISOR',
        scopeType: 'PARK',
        parkId: 'CAMPUS-A',
        rootAreaIds: [],
      },
    ],
  }
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname.replace('/api/v1', '')
    const ok = (data: unknown) => route.fulfill({ json: { code: 'OK', data } })
    if (path === '/auth/login')
      return ok({
        accessToken: 'fixture',
        expiresAt: new Date(Date.now() + 3600000).toISOString(),
        user,
      })
    if (path === '/auth/me') return ok(user)
    if (path === '/health') return ok({ status: 'UP' })
    if (path === '/areas') return ok([{ areaId: 'a-1', name: '办公楼 / 一层' }])
    if (path === '/issues' || path === '/workorders') {
      requests.push(url)
      const issue = {
        issueKey: 'anomaly:a1',
        sourceType: 'anomaly',
        sourceId: 'a1',
        title: '摄像机视频中断',
        priority: 'P2',
        stage: 'TODO',
        currentCondition: 'ABNORMAL',
        affectedCount: 1,
        openedAt: '2026-12-01T01:00:00Z',
        nextAction: 'ARRANGE_REPAIR',
        devices: [{ deviceId: 'd1', name: '大厅摄像机', areaPath: '办公楼 / 一层 / 大厅' }],
      }
      const order = {
        workOrderId: '1',
        workOrderNo: 'WO-001',
        title: '大厅摄像机维修',
        sourceType: 'INCIDENT',
        priority: 'P2',
        status: url.searchParams.get('status') || 'OPEN',
        deviceItems: [{ deviceId: 'd1', deviceRole: 'MAIN', deviceNameSnapshot: '大厅摄像机' }],
      }
      return ok({
        items: [path === '/issues' ? issue : order],
        total: 41,
        page: Number(url.searchParams.get('page') || 1),
        size: 20,
      })
    }
    return ok([])
  })
  await page.goto('/login')
  await page.getByLabel('账号', { exact: true }).fill('supervisor')
  await page.getByLabel('密码', { exact: true }).fill('fixture')
  await page.getByRole('button', { name: '进入工作台' }).click()
  await expect(page).toHaveURL(/dashboard$/)
  return requests
}

test('异常筛选直接应用并重置分页，保留来源范围', async ({ page }) => {
  const requests = await fixture(page)
  await page.goto('/alarms?page=3&deviceId=d1')
  await expect(page.locator('.queue-table tbody tr')).toHaveCount(1)
  await expect(page.locator('input[type="datetime-local"]')).toHaveCount(0)
  await page.getByLabel('优先级', { exact: true }).selectOption('P1')
  await expect.poll(() => requests.at(-1)?.searchParams.get('priority')).toBe('P1')
  expect(requests.at(-1)?.searchParams.get('page')).toBe('1')
  expect(requests.at(-1)?.searchParams.get('deviceId')).toBe('d1')
  await page.getByLabel('区域', { exact: true }).selectOption('a-1')
  await expect.poll(() => requests.at(-1)?.searchParams.get('areaId')).toBe('a-1')
  await page.getByRole('button', { name: '已结束', exact: true }).click()
  await expect.poll(() => requests.at(-1)?.searchParams.get('stage')).toBe('ENDED')
  await page.getByRole('button', { name: '取消设备筛选' }).click()
  await expect.poll(() => requests.at(-1)?.searchParams.has('deviceId')).toBe(false)
  await expect(page).toHaveURL(/priority=P1/)
})

test('时间草稿取消不查询，倒置范围被阻止，应用后按真实时区查询', async ({ page }) => {
  const requests = await fixture(page)
  await page.goto('/alarms')
  await expect(page.locator('.queue-table tbody tr')).toHaveCount(1)
  const trigger = page.getByRole('button', { name: '全部时间', exact: true })
  await trigger.click()
  const count = requests.length
  await page.getByLabel('开始时间', { exact: true }).fill('2026-12-02T09:00')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: '全部时间' })).toHaveCount(0)
  await expect(trigger).toBeFocused()
  expect(requests.length).toBe(count)
  await trigger.click()
  await expect(page.getByLabel('开始时间', { exact: true })).toHaveValue('')
  await page.getByLabel('开始时间', { exact: true }).fill('2026-12-02T09:00')
  await page.getByLabel('结束时间', { exact: true }).fill('2026-12-01T09:00')
  await page.getByRole('button', { name: '应用', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('结束时间不能早于开始时间')
  expect(requests.length).toBe(count)
  await page.getByLabel('结束时间', { exact: true }).fill('2026-12-03T10:00')
  const expected = await page.evaluate(() => new Date('2026-12-02T09:00').toISOString())
  await page.getByRole('button', { name: '应用', exact: true }).click()
  await expect.poll(() => requests.at(-1)?.searchParams.get('from')).toBe(expected)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await page.reload()
  await page.getByRole('button', { name: '12/2 – 12/3', exact: true }).click()
  await expect(page.getByLabel('开始时间', { exact: true })).toHaveValue('2026-12-02T09:00')
  await page.getByRole('button', { name: '不限时间' }).click()
  await expect.poll(() => requests.at(-1)?.searchParams.has('from')).toBe(false)
})

test('工单阶段和细分状态使用原接口，筛选与清除来源保持一致', async ({ page }) => {
  const requests = await fixture(page)
  await page.goto('/workorders?page=3&deviceId=d1&priority=P2')
  await expect(page.locator('.queue-table tbody tr')).toHaveCount(1)
  await page.getByRole('button', { name: '待我验收', exact: true }).click()
  await expect.poll(() => requests.at(-1)?.searchParams.get('status')).toBe('VERIFYING')
  expect(requests.at(-1)?.searchParams.get('page')).toBe('1')
  expect(requests.at(-1)?.searchParams.get('priority')).toBe('P2')
  await page.getByLabel('更多工单状态').selectOption('RETURNED')
  await expect.poll(() => requests.at(-1)?.searchParams.get('status')).toBe('RETURNED')
  await expect(page.getByRole('button', { name: '待我验收', exact: true })).toHaveAttribute(
    'aria-pressed',
    'false',
  )
  await page.getByRole('button', { name: '建单时间', exact: true }).click()
  await page.getByRole('button', { name: '近 7 天', exact: true }).click()
  await expect.poll(() => requests.at(-1)?.searchParams.has('from')).toBe(true)
  await page.getByRole('button', { name: '取消来源筛选' }).click()
  await expect.poll(() => requests.at(-1)?.searchParams.has('deviceId')).toBe(false)
  expect(requests.at(-1)?.searchParams.get('status')).toBe('RETURNED')
  await page.getByRole('button', { name: /^全部工单/ }).click()
  await expect.poll(() => requests.at(-1)?.searchParams.has('status')).toBe(false)
})

for (const width of [1600, 1440, 1280, 1024]) {
  test(`两个页面筛选栏在 ${width} 桌面宽度下可用`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 })
    await fixture(page)
    for (const path of ['/alarms', '/workorders']) {
      await page.goto(path)
      await expect(page.locator('.queue-table tbody tr')).toHaveCount(1)
      const height = await page
        .locator('.queue-toolbar')
        .evaluate((el) => el.getBoundingClientRect().height)
      expect(height).toBeLessThanOrEqual(116)
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      const time = page.locator('.queue-popover > button')
      await time.click()
      const box = await page.getByRole('dialog').boundingBox()
      expect(box!.x).toBeGreaterThanOrEqual(0)
      expect(box!.x + box!.width).toBeLessThanOrEqual(width)
      await page.getByRole('heading', { level: 1 }).click()
      await expect(page.getByRole('dialog')).toHaveCount(0)
    }
  })
}
