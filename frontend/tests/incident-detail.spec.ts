import { expect, test, type Page } from '@playwright/test'
const rootId = '811126be-ba14-4bfd-86db-fa3007727b4d'
function evidence(n: number, recovery = false) {
  return {
    evidenceId: `evidence-${n}`,
    eventId: `event-${n}`,
    anomalyId: 'anomaly-root',
    evidenceType: recovery ? 'RECOVERY' : 'OBSERVATION',
    occurredAt: `2026-11-30T01:${String(n).padStart(2, '0')}:00Z`,
    receivedAt: `2026-11-30T02:${String(n).padStart(2, '0')}:00Z`,
    summaryJson: JSON.stringify({
      deviceId: rootId,
      anomalyType: 'DEVICE_CONNECTION_LOST',
      resourceKey: 'device',
      token: 'fixture-secret-must-not-appear',
      note: '<img src=x onerror=alert(1)>',
    }),
  }
}
async function fixture(page: Page, options: { readonly?: boolean; open?: boolean } = {}) {
  const state = {
    deviceFailure: false,
    writes: [] as { path: string; body: Record<string, unknown> }[],
    holdClose: false,
    release: undefined as (() => void) | undefined,
    blocked: false,
    deviceReads: [] as string[],
    incident: {
      incidentId: 'fixture-0',
      incidentNo: 'INC-READABLE',
      title: '交换机及下联设备通信异常',
      status: options.open ? 'OPEN' : 'PENDING_REVIEW',
      priority: 'P2',
      rootCauseStatus: 'UNCONFIRMED',
      confirmedRootCauseText: null,
      version: 1,
      openedAt: '2026-11-30T01:00:00Z',
      candidateRootDeviceId: rootId,
      anomalyLinks: [
        { anomalyId: 'anomaly-root', deviceId: rootId },
        { anomalyId: 'anomaly-camera', deviceId: 'camera' },
      ],
      evidenceReferences: [
        ...Array.from({ length: 13 }, (_, i) => evidence(i)),
        evidence(13, true),
        evidence(14, true),
      ],
      workOrders: [] as { workOrderId: number; workOrderNo: string; status: string }[] | null,
      workOrdersAvailability: 'AVAILABLE',
      pendingWorkOrderOperations: [] as string[],
    },
  }
  const user = {
    userId: 'fixture-user',
    loginName: 'supervisor',
    displayName: '运维主管',
    roleCodes: [options.readonly ? 'OPS_OPERATOR' : 'OPS_SUPERVISOR'],
    authorizationVersion: 1,
    permissionCodes: [
      'device.read',
      'incident.read',
      'anomaly.read',
      'workorder.read',
      ...(options.readonly
        ? []
        : ['incident.review', 'incident.priority.change', 'incident.close', 'workorder.create']),
    ],
    scopeSummaries: [
      {
        grantId: 'fixture',
        roleCode: 'OPS_SUPERVISOR',
        scopeType: 'PARK',
        parkId: 'CAMPUS-A',
        rootAreaIds: [],
        assignmentRelation: null,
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
        accessToken: 'offline-ui-fixture',
        expiresAt: new Date(Date.now() + 3600000).toISOString(),
        user,
      })
    if (path === '/auth/me') return ok(user)
    if (req.method() !== 'GET') {
      state.writes.push({ path, body: req.postDataJSON() })
      if (path.endsWith('/close')) {
        if (state.holdClose)
          await new Promise<void>((resolve) => {
            state.release = resolve
          })
        state.blocked = true
        return route.fulfill({
          status: 409,
          json: { code: 'VERSION_CONFLICT', message: '出现新观测，需重新核查' },
        })
      }
      state.incident.status = 'OPEN'
      state.incident.version++
      return ok({ incidentId: state.incident.incidentId })
    }
    if (path === '/health') return ok({ status: 'UP' })
    if (path === '/devices/summary')
      return ok({ total: 2, online: 0, offline: 2, unknown: 0, stale: 0, abnormal: 2 })
    if (path.startsWith('/devices/')) {
      state.deviceReads.push(path)
      if (state.deviceFailure)
        return route.fulfill({
          status: 503,
          json: { code: 'UNAVAILABLE', message: '设备服务暂不可用' },
        })
      return ok({
        deviceId: path.split('/').at(-1),
        name: path.includes(rootId) ? '入口交换机' : '入口摄像机',
        areaName: '入口门岗',
      })
    }
    if (path.endsWith('/closure-check'))
      return ok({
        incidentId: state.incident.incidentId,
        incidentVersion: state.incident.version,
        checkedAt: new Date().toISOString(),
        eligible: !state.blocked,
        checks: [
          {
            code: 'ANOMALIES',
            status: state.blocked ? 'BLOCKED' : 'PASS',
            reason: state.blocked ? '有新观测' : '已核实',
            sourceCheckedAt: new Date().toISOString(),
          },
        ],
      })
    if (path.startsWith('/incidents/'))
      return ok({ ...state.incident, incidentId: path.split('/').at(-1) })
    if (path === '/incidents')
      return ok({
        items: Array.from({ length: 18 }, (_, i) => ({
          ...state.incident,
          incidentId: `fixture-${i}`,
        })),
        total: 60,
        page: 3,
        size: 20,
      })
    if (path.startsWith('/anomalies/'))
      return ok({
        anomalyId: 'anomaly-root',
        deviceId: rootId,
        anomalyType: 'DEVICE_CONNECTION_LOST',
        status: 'ACTIVE',
        version: 1,
        evidenceReferences: state.incident.evidenceReferences,
      })
    if (path === '/workorders' || path === '/anomalies')
      return ok({ items: [], total: 0, page: 1, size: 20 })
    return ok([])
  })
  await page.goto('/login')
  await page.getByLabel('账号', { exact: true }).fill('supervisor')
  await page.getByLabel('密码', { exact: true }).fill('offline-fixture')
  await page.getByRole('button', { name: '进入工作台' }).click()
  await expect(page).toHaveURL(/dashboard$/)
  return state
}
async function open(page: Page) {
  await page.goto('/alarms?status=PENDING_REVIEW&priority=P2&page=3&id=fixture-0')
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('button', { name: '关闭详情' })).toBeEnabled()
  return dialog
}
async function mask(page: Page) {
  await page.mouse.click(20, 300)
}

test('overview uses names, keeps raw IDs and repeated records folded, and exposes one primary review action', async ({
  page,
}) => {
  const state = await fixture(page)
  const dialog = await open(page)
  await expect(dialog).toContainText('入口交换机')
  await expect(dialog).toContainText('入口门岗')
  await expect(dialog).toContainText('根因待确认')
  expect(await dialog.innerText()).not.toContain(rootId)
  await expect(dialog.locator('.incident-evidence-record')).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '确认需要处置', exact: true })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '确认根因', exact: true })).toBeHidden()
  await dialog.getByText('更多操作', { exact: true }).click()
  await expect(dialog.getByRole('button', { name: '确认根因', exact: true })).toBeVisible()
  expect(state.writes).toEqual([])
})
test('backdrop closing preserves list filters, scroll position and keyboard origin', async ({
  page,
}) => {
  await fixture(page)
  await page.goto('/alarms?status=PENDING_REVIEW&priority=P2&page=3')
  const trigger = page.locator('tbody tr').nth(10).getByRole('button', { name: '详情与研判' })
  await trigger.scrollIntoViewIfNeeded()
  await trigger.focus()
  const before = await page.evaluate(() => scrollY)
  await trigger.click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect(page.getByRole('button', { name: '关闭详情' })).toBeEnabled()
  await mask(page)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page).toHaveURL(/status=PENDING_REVIEW.*priority=P2.*page=3/)
  await expect(page).not.toHaveURL(/[?&]id=/)
  expect(new URL(page.url()).searchParams.has('id')).toBe(false)
  await expect(trigger).toBeFocused()
  expect(await page.evaluate(() => scrollY)).toBe(before)
})
test('inside clicks and drags outside do not close; dirty review survives mask, Escape and close button', async ({
  page,
}) => {
  await fixture(page)
  const dialog = await open(page)
  const box = (await dialog.boundingBox())!
  await page.mouse.click(box.x + 8, box.y + 150)
  await expect(dialog).toBeVisible()
  await page.mouse.move(box.x + 10, box.y + 150)
  await page.mouse.down()
  await page.mouse.move(20, 300)
  await page.mouse.up()
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button', { name: '确认需要处置', exact: true }).click()
  const input = dialog.getByLabel('依据与原因', { exact: true })
  await input.fill('请核查上游供电')
  for (const method of ['mask', 'escape', 'close']) {
    if (method === 'mask') await mask(page)
    else if (method === 'escape') await page.keyboard.press('Escape')
    else await dialog.getByRole('button', { name: '关闭详情' }).click()
    await expect(dialog.getByRole('alert')).toContainText('还有未保存的内容')
    await dialog.getByRole('button', { name: '继续编辑' }).click()
    await expect(input).toHaveValue('请核查上游供电')
  }
  await mask(page)
  await dialog.getByRole('button', { name: '放弃并关闭' }).click()
  await expect(dialog).toHaveCount(0)
})
test('grouping separates recovery from observations and all records remain accessible with escaped redacted payloads', async ({
  page,
}) => {
  const state = await fixture(page)
  const dialog = await open(page)
  await dialog.getByRole('tab', { name: '异常与证据' }).click()
  const groups = dialog.locator('.incident-evidence-group')
  await expect(groups).toHaveCount(2)
  await expect(groups.first()).toContainText('13 条记录')
  await expect(groups.last()).toContainText('恢复')
  await groups.first().locator(':scope > summary').click()
  await expect(groups.first().locator('.incident-evidence-record:visible')).toHaveCount(5)
  await groups.first().getByRole('button', { name: '再显示 5 条记录' }).click()
  await groups.first().getByRole('button', { name: '再显示 5 条记录' }).click()
  await expect(groups.first().locator('.incident-evidence-record:visible')).toHaveCount(13)
  await groups.last().locator(':scope > summary').click()
  await expect(dialog.locator('.incident-evidence-record:visible')).toHaveCount(
    state.incident.evidenceReferences.length,
  )
  const record = groups.first().locator('.incident-evidence-record').first()
  await expect(record).toContainText('发生时间')
  await expect(record).toContainText('接收时间')
  await record.getByText('原始证据与定位信息', { exact: true }).click()
  await expect(record.locator('pre')).toContainText('evidence-0')
  await expect(record.locator('pre')).toContainText('<img src=x onerror=alert(1)>')
  await expect(record.locator('pre')).not.toContainText('fixture-secret-must-not-appear')
  await expect(dialog.locator('img')).toHaveCount(0)
  expect(state.writes).toEqual([])
})
test('unavailable device names and unavailable repair progress are not reported as healthy or empty', async ({
  page,
}) => {
  const state = await fixture(page)
  state.deviceFailure = true
  state.incident.workOrders = null
  state.incident.workOrdersAvailability = 'UNAVAILABLE'
  const dialog = await open(page)
  await expect(dialog).toContainText('设备信息待核对')
  await expect(dialog.getByRole('button', { name: '确认需要处置', exact: true })).toBeVisible()
  await dialog.getByRole('tab', { name: '维修进度' }).click()
  await expect(dialog).toContainText('维修进度暂未完整取得')
  await expect(dialog).not.toContainText('尚无关联维修工单')
})
test('nested evidence closes only the top drawer and leaves the incident open', async ({
  page,
}) => {
  await fixture(page)
  const dialog = await open(page)
  await dialog.getByRole('tab', { name: '异常与证据' }).click()
  await dialog.getByText('关联异常 · 2 项', { exact: true }).click()
  await dialog.getByRole('button', { name: '核查异常', exact: true }).first().click()
  const nested = page.getByRole('dialog', { name: '异常证据核查', exact: true })
  await expect(nested).toBeVisible()
  await expect(nested.getByRole('button', { name: '关闭详情' })).toBeEnabled()
  await mask(page)
  await expect(nested).toHaveCount(0)
  await expect(page.getByRole('dialog')).toHaveCount(1)
})
test('closure input uses the same dirty guard and pending submissions cannot be dismissed', async ({
  page,
}) => {
  const state = await fixture(page, { open: true })
  const dialog = await open(page)
  await dialog.getByRole('button', { name: '核查并关闭故障', exact: true }).click()
  const confirm = dialog.getByRole('button', { name: '确认关闭故障', exact: true })
  await expect(confirm).toBeEnabled()
  const reason = dialog.getByLabel('关闭依据', { exact: true })
  await reason.fill('已现场独立核查')
  await mask(page)
  await expect(dialog.getByRole('alert')).toContainText('还有未保存')
  await dialog.getByRole('button', { name: '继续编辑' }).click()
  state.holdClose = true
  await confirm.click()
  await expect.poll(() => typeof state.release).toBe('function')
  await expect(dialog.getByRole('button', { name: '关闭详情' })).toBeDisabled()
  await mask(page)
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  state.release!()
  await expect(dialog.getByRole('alert')).toContainText('出现新观测')
  await expect(reason).toHaveValue('已现场独立核查')
  await expect(confirm).toBeDisabled()
  expect(state.writes).toHaveLength(1)
})
test('review remains explicit and does not automatically confirm a candidate root cause', async ({
  page,
}) => {
  const state = await fixture(page)
  const dialog = await open(page)
  await dialog.getByRole('button', { name: '确认需要处置', exact: true }).click()
  await expect(dialog).toContainText('确认需要处置不代表已确认根因')
  await dialog.getByLabel('依据与原因', { exact: true }).fill('现场影响需安排处置')
  expect(state.writes).toHaveLength(0)
  await dialog.getByRole('button', { name: '确认提交', exact: true }).click()
  await expect(dialog).toContainText('根因待确认')
  await expect(dialog.getByRole('button', { name: '关闭详情' })).toBeEnabled()
  expect(state.writes).toHaveLength(1)
  expect(state.writes[0]!.body).toMatchObject({
    decision: 'CONFIRM',
    expectedVersion: 1,
    reason: '现场影响需安排处置',
  })
  expect(state.writes[0]!.path).toBe('/incidents/fixture-0/review')
})
test('readonly access and mobile keyboard navigation keep the evidence usable without write controls', async ({
  page,
}) => {
  await fixture(page, { readonly: true })
  const dialog = await open(page)
  await expect(dialog.getByRole('button', { name: '确认需要处置', exact: true })).toHaveCount(0)
  await expect(dialog.getByText('更多操作', { exact: true })).toHaveCount(0)
  await dialog.getByRole('tab', { name: '故障概览' }).focus()
  await page.keyboard.press('ArrowRight')
  await expect(dialog.getByRole('tab', { name: '异常与证据' })).toBeFocused()
  await expect(dialog.getByRole('tab', { name: '异常与证据' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  for (const width of [1024, 390]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  }
  await page.emulateMedia({ reducedMotion: 'reduce' })
  expect(await dialog.evaluate((el) => getComputedStyle(el).animationName)).toBe('none')
})

test('resource groups paginate without discarding records and malformed evidence remains inspectable', async ({
  page,
}) => {
  const state = await fixture(page)
  state.incident.evidenceReferences = Array.from({ length: 10 }, (_, i) => ({
    ...evidence(i),
    summaryJson:
      i < 8
        ? JSON.stringify({
            deviceId: rootId,
            anomalyType: 'DEVICE_CONNECTION_LOST',
            resourceKey: 'port-' + i,
          })
        : '{invalid-json-' + i,
  }))
  const dialog = await open(page)
  await dialog.getByRole('tab', { name: '异常与证据' }).click()
  await expect(dialog.locator('.incident-evidence-group')).toHaveCount(6)
  await expect(dialog.getByRole('navigation', { name: '证据分组分页' })).toContainText('共 10 组')
  await dialog.getByRole('button', { name: '下一组证据', exact: true }).click()
  const groups = dialog.locator('.incident-evidence-group')
  await expect(groups).toHaveCount(4)
  await groups.last().locator(':scope > summary').click()
  await groups.last().getByText('原始证据与定位信息', { exact: true }).click()
  await expect(groups.last().locator('pre')).toContainText('{invalid-json-9')
  await dialog.getByRole('button', { name: '上一组证据', exact: true }).click()
  await expect(groups).toHaveCount(6)
  expect(state.writes).toEqual([])
})

test('mobile close stays on one line and the unsaved notice sits below the sticky title', async ({
  page,
}) => {
  await fixture(page)
  await page.setViewportSize({ width: 390, height: 844 })
  const dialog = await open(page)
  const close = dialog.getByRole('button', { name: '关闭详情' })
  expect((await close.boundingBox())!.height).toBeLessThanOrEqual(48)
  await dialog.getByRole('button', { name: '确认需要处置', exact: true }).click()
  await dialog.getByLabel('依据与原因', { exact: true }).fill('手机端未保存依据')
  await page.keyboard.press('Escape')
  const notice = dialog.getByRole('alert')
  await expect(notice).toBeVisible()
  const heading = (await dialog.locator('.drawer-heading').boundingBox())!
  const prompt = (await notice.boundingBox())!
  expect(prompt.y).toBeGreaterThanOrEqual(heading.y + heading.height)
  await notice.getByRole('button', { name: '继续编辑' }).click()
  await expect(dialog.getByLabel('依据与原因', { exact: true })).toHaveValue('手机端未保存依据')
})
