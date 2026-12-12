import { expect, test, type Page } from '@playwright/test'
async function fixture(page: Page, readonly = false) {
  const deviceId = 'switch-1'
  const state = {
    writes: [] as { path: string; body: Record<string, unknown> }[],
    requests: [] as string[],
    progressDown: false,
    readFailure: false,
    hold: false,
    release: undefined as (() => void) | undefined,
    blocked: false,
    issue: {
      issueKey: 'incident:i-1',
      sourceType: 'incident',
      sourceId: 'i-1',
      title: '入口设备通信异常',
      priority: 'P2',
      nativeStatus: 'OPEN',
      stage: 'TODO',
      version: 1,
      openedAt: '2026-11-30T01:00:00Z',
      affectedCount: 1,
      currentCondition: 'ABNORMAL',
      conditionAvailability: 'AVAILABLE',
      workOrdersAvailability: 'AVAILABLE',
      workOrderProgress: { total: 0, active: 0, verifying: 0, pending: 0 },
      nextAction: 'ARRANGE_REPAIR',
      devices: [
        {
          deviceId,
          name: '入口交换机',
          assetCode: 'SW-01',
          areaId: 'a-1',
          areaPath: '园区入口 / 地面层 / 门岗',
          connectivityStatus: 'ONLINE',
          healthStatus: 'FAULT',
        },
      ],
      handlingHistory: [],
      detail: {
        incidentId: 'i-1',
        status: 'OPEN',
        version: 1,
        anomalyLinks: [{ anomalyId: 'a-1', deviceId }],
        evidenceReferences: Array.from({ length: 13 }, (_, i) => ({
          evidenceId: 'e-' + i,
          anomalyId: 'a-1',
          evidenceType: 'OBSERVATION',
          occurredAt: '2026-11-30T01:00:00Z',
          receivedAt: '2026-11-30T01:00:01Z',
          summaryJson: {
            deviceId,
            anomalyType: 'DEVICE_CONNECTION_LOST',
            token: 'hidden-secret',
            note: '<img src=x onerror=alert(1)>',
          },
        })),
        workOrders: [],
      },
    },
  }
  const user = {
    userId: 'fixture',
    loginName: 'supervisor',
    displayName: '主管',
    roleCodes: ['OPS_SUPERVISOR'],
    authorizationVersion: 1,
    permissionCodes: [
      'device.read',
      'incident.read',
      'anomaly.read',
      'workorder.read',
      'agent.use',
      ...(readonly
        ? []
        : ['incident.review', 'incident.close', 'incident.priority.change', 'workorder.create']),
    ],
    scopeSummaries: [
      {
        grantId: 'g',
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
      path = decodeURIComponent(url.pathname.replace('/api/v1', ''))
    const ok = (data: unknown) => route.fulfill({ json: { code: 'OK', data } })
    if (path === '/auth/login')
      return ok({
        accessToken: 'fixture',
        expiresAt: new Date(Date.now() + 3600000).toISOString(),
        user,
      })
    if (path === '/auth/me') return ok(user)
    if (req.method() !== 'GET') {
      state.writes.push({ path, body: req.postDataJSON() })
      if (state.hold) await new Promise<void>((resolve) => (state.release = resolve))
      if (path.endsWith('/close')) {
        state.blocked = true
        return route.fulfill({
          status: 409,
          json: { code: 'VERSION_CONFLICT', message: '出现新观测，需重新核查' },
        })
      }
      if (path.endsWith('/no-dispatch')) {
        state.issue.stage = 'ENDED'
        state.issue.nativeStatus = 'NO_DISPATCH'
        state.issue.version++
      }
      return ok({ issueKey: state.issue.issueKey })
    }
    state.requests.push(path + url.search)
    if (path === '/health') return ok({ status: 'UP' })
    if (path === '/devices/summary')
      return ok({ total: 1, online: 1, offline: 0, unknown: 0, stale: 0, abnormal: 1 })
    if (path === '/issues' && state.readFailure)
      return route.fulfill({
        status: 503,
        json: { code: 'DEPENDENCY_UNAVAILABLE', message: '异常列表暂不可用' },
      })
    if (path === '/issues')
      return ok({
        items: url.searchParams.get('stage') === 'WAITING_CONFIRM' ? [] : [state.issue],
        total: 1,
        page: 1,
        size: 20,
      })
    if (path.startsWith('/issues/'))
      return ok({
        ...state.issue,
        workOrdersAvailability: state.progressDown ? 'UNAVAILABLE' : 'AVAILABLE',
      })
    if (path.endsWith('/closure-check'))
      return ok({
        incidentId: 'i-1',
        incidentVersion: 1,
        checkedAt: new Date().toISOString(),
        eligible: !state.blocked,
        checks: [
          {
            code: 'OBSERVATIONS',
            status: state.blocked ? 'BLOCKED' : 'PASS',
            reason: state.blocked ? '尚未确认视频取流恢复' : '已核实',
            sourceCheckedAt: new Date().toISOString(),
          },
        ],
      })
    if (path.startsWith('/devices/')) return ok({ deviceId, name: '入口交换机', areaName: '门岗' })
    if (path === '/workorders') return ok({ items: [], total: 0, page: 1, size: 20 })
    if (path === '/workorder-operations') return ok([])
    if (path === '/agent/conversations') return ok({ items: [], total: 0, page: 1, size: 20 })
    return ok([])
  })
  await page.goto('/login')
  await page.getByLabel('账号', { exact: true }).fill('supervisor')
  await page.getByLabel('密码', { exact: true }).fill('fixture')
  await page.getByRole('button', { name: '进入工作台' }).click()
  await expect(page).toHaveURL(/dashboard$/)
  await page.goto('/alarms?priority=P2&page=3')
  await expect(page.locator('.issue-table tbody tr')).toHaveCount(1)
  return state
}
async function open(page: Page) {
  await page.getByRole('button', { name: '查看并处理', exact: true }).click()
  const d = page.getByRole('dialog')
  await expect(d.getByRole('link', { name: '入口交换机', exact: true }).first()).toBeVisible()
  return d
}
test('unified queue uses five supervisor entries and readable location, state and actions', async ({
  page,
}) => {
  const state = await fixture(page)
  await expect(page.locator('.sidebar nav a')).toHaveText([
    '运维工作台',
    '设备监控',
    '异常处理',
    '维修工单',
    'AI 运维助手',
  ])
  const d = await open(page)
  await expect(d).toContainText('园区入口 / 地面层 / 门岗')
  await expect(d).toContainText('异常持续')
  await expect(d.getByRole('link', { name: '安排维修', exact: true })).toBeVisible()
  expect(await d.innerText()).not.toContain('switch-1')
  await expect(d.locator('.incident-evidence-record:visible')).toHaveCount(0)
  expect(state.writes).toEqual([])
})
test('backdrop and Escape close a clean drawer and preserve filters and focus', async ({
  page,
}) => {
  await fixture(page)
  const trigger = page.getByRole('button', { name: '查看并处理', exact: true })
  await open(page)
  await page.mouse.click(20, 300)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page).toHaveURL(/priority=P2.*page=3/)
  await expect(trigger).toBeFocused()
  await open(page)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
})
test('dirty disposition survives mask and Escape, pending submit cannot be dismissed', async ({
  page,
}) => {
  const state = await fixture(page)
  const d = await open(page)
  await d.getByRole('button', { name: '无需派修', exact: true }).click()
  await d.getByLabel('处理说明', { exact: true }).fill('现场核查本次无需维修')
  await page.mouse.click(20, 300)
  await expect(d.getByRole('alert')).toContainText('还有未保存')
  await d.getByRole('button', { name: '继续编辑' }).click()
  await page.keyboard.press('Escape')
  await d.getByRole('button', { name: '继续编辑' }).click()
  await d.getByRole('checkbox').check()
  state.hold = true
  await d.getByRole('button', { name: '确认提交', exact: true }).click()
  await expect.poll(() => typeof state.release).toBe('function')
  await expect(d.getByRole('button', { name: '关闭详情' })).toBeDisabled()
  await page.mouse.click(20, 300)
  await expect(d).toBeVisible()
  state.release!()
  await expect(d.getByRole('button', { name: '重新处理', exact: true })).toBeVisible()
  expect(state.writes[0]!.body).toMatchObject({ expectedVersion: 1, acknowledgeActive: true })
  expect(state.issue.currentCondition).toBe('ABNORMAL')
})
test('evidence is grouped, paged, escaped and secrets are redacted', async ({ page }) => {
  await fixture(page)
  const d = await open(page)
  await d.getByText('观测证据 · 13', { exact: true }).click()
  const group = d.locator('.incident-evidence-group')
  await expect(group).toHaveCount(1)
  await group.locator(':scope > summary').click()
  await expect(group.locator('.incident-evidence-record:visible')).toHaveCount(5)
  await group.getByRole('button', { name: '再显示 5 条记录' }).click()
  await group.getByRole('button', { name: '再显示 5 条记录' }).click()
  await expect(group.locator('.incident-evidence-record:visible')).toHaveCount(13)
  await group
    .locator('.incident-evidence-record')
    .first()
    .getByText('原始证据与定位信息', { exact: true })
    .click()
  await expect(group.locator('pre').first()).not.toContainText('hidden-secret')
  await expect(group.locator('pre').first()).toContainText('<img src=x onerror=alert(1)>')
  await expect(d.locator('img')).toHaveCount(0)
})
test('先展示排查对象和反证，进一步核查只显示当前可见依据', async ({ page }) => {
  const state = await fixture(page, true)
  Object.assign(state.issue.detail, {
    diagnosis: {
      kind: 'UPSTREAM',
      priorityDeviceId: 'switch-1',
      summary: '多台设备同时失联',
      supportingEvidence: ['两条支路在同一时间中断'],
      counterEvidence: ['缺少供电记录'],
      nextSteps: ['核查上联端口'],
      evidenceIds: ['e-0', 'missing'],
      observedAt: state.issue.openedAt,
    },
  })
  Object.assign(state.issue.devices[0]!, {
    healthReason: '上联状态待查',
    healthObservedAt: state.issue.openedAt,
  })
  const dialog = await open(page)
  const block = dialog.getByRole('region', { name: '排查建议' })
  await expect(block.getByRole('link')).toHaveAttribute('href', '/devices?id=switch-1')
  await expect(block).toContainText('缺少供电记录')
  await expect(dialog).toContainText('上联状态待查')
  await block.getByText('查看判断依据').click()
  await expect(block.getByText('两条支路在同一时间中断')).toBeVisible()
  await expect(block).not.toContainText('hidden-secret')
  await expect(block.getByRole('checkbox')).toHaveCount(0)
  expect(state.writes).toEqual([])
})

test('证据不足时不推荐具体设备，已确认根因优先于旧建议', async ({ page }) => {
  const state = await fixture(page)
  Object.assign(state.issue.detail, {
    diagnosis: {
      kind: 'INSUFFICIENT',
      priorityDeviceId: 'switch-1',
      summary: '缺少现场记录',
      supportingEvidence: [],
      counterEvidence: [],
      nextSteps: [],
      evidenceIds: [],
      observedAt: null,
    },
  })
  const dialog = await open(page)
  const block = dialog.getByRole('region', { name: '排查建议' })
  await expect(block).toContainText('信息待补充')
  await expect(block.getByRole('link')).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  Object.assign(state.issue.detail, {
    rootCauseStatus: 'CONFIRMED',
    confirmedRootCauseText: '光纤折损',
  })
  await open(page)
  await expect(block).toHaveCount(0)
  await expect(dialog).toContainText('光纤折损')
})

test('关联路径说明发生顺序，根因提交仅引用主动选择且仍关联的证据', async ({ page }) => {
  const state = await fixture(page)
  const issue = state.issue
  issue.devices.push({ ...issue.devices[0]!, deviceId: 'ipc-2', name: '门岗摄像机' })
  Object.assign(issue.detail, {
    correlationCandidates: [
      {
        candidateId: 'group-1',
        candidateRootDeviceId: 'switch-1',
        windowSeconds: 120,
        confidence: 0.95,
        evidencePathCompleteness: 'INCOMPLETE',
        evidencePathJson: [
          { upstreamSwitchId: 'switch-1', downstreamDeviceId: 'ipc-2', deltaSeconds: -8 },
        ],
        lateClues: [
          {
            deviceId: 'not-in-list',
            observedAt: issue.openedAt,
            reason: '已有人工决定，请重新核查',
          },
        ],
      },
    ],
    anomalyLinks: [
      ...issue.detail.anomalyLinks,
      { anomalyId: 'retired', deviceId: 'ipc-2', unlinkedAt: issue.openedAt },
    ],
  })
  issue.detail.evidenceReferences[0]!.anomalyId = 'retired'
  const d = await open(page)
  const why = d.getByRole('region', { name: '故障关联依据' })
  await expect(why).toContainText('根因尚未确认')
  await expect(why).toContainText('影响范围可能不完整')
  await expect(why).toContainText('尚未计入影响范围')
  await expect(why).toContainText('待核查设备 1')
  await expect(why).not.toContainText(/0\.95|95%|not-in-list/)
  await why.getByText(/事发时的直连关系/).click()
  await expect(why.getByText('比上游早 8 秒')).toBeVisible()
  await d.getByText('更多操作', { exact: true }).click()
  await d.getByRole('button', { name: '确认根因', exact: true }).click()
  await d.getByLabel('根因结论').fill('现场确认接入交换机故障')
  await d.getByLabel('处理说明', { exact: true }).fill('已核对现场和失联记录')
  const submit = d.getByRole('button', { name: '确认提交', exact: true })
  await expect(submit).toBeDisabled()
  const list = d.getByRole('region', { name: '选择根因证据' })
  await expect(list.locator('.incident-evidence-group')).toHaveCount(1)
  await list.locator('.incident-evidence-group > summary').click()
  await list.getByLabel('选作根因依据').first().check()
  await submit.click()
  await expect.poll(() => state.writes.length).toBe(1)
  expect(state.writes[0]!.body).toMatchObject({ expectedVersion: 1, evidenceReferenceIds: ['e-1'] })
})
test('unavailable repair authority is not empty progress and blocks disposition actions', async ({
  page,
}) => {
  const state = await fixture(page)
  state.progressDown = true
  const d = await open(page)
  await expect(d).toContainText('维修进度暂时无法核实')
  await expect(d.getByRole('button', { name: '无需派修', exact: true })).toHaveCount(0)
  await expect(d.getByRole('link', { name: '安排维修', exact: true })).toHaveCount(0)
})
test('closure keeps human inputs on a new blocking observation', async ({ page }) => {
  const state = await fixture(page)
  const d = await open(page)
  await d.getByRole('button', { name: '确认处理结果', exact: true }).click()
  await d.getByLabel('确认依据', { exact: true }).fill('现场已核查')
  const b = d.getByRole('button', { name: '确认结束处理', exact: true })
  const result = d.getByLabel('处置结果', { exact: true })
  await expect(result).toHaveValue('')
  await expect(b).toBeDisabled()
  await result.fill('已重新接线')
  await b.click()
  await expect(d.getByRole('alert')).toContainText('出现新观测')
  await expect(d.locator('.issue-closure-blockers')).toContainText('尚未确认视频取流恢复')
  await expect(result).toHaveValue('已重新接线')
  await expect(d.getByLabel('确认依据', { exact: true })).toHaveValue('现场已核查')
  await expect(b).toBeDisabled()
  expect(state.writes).toHaveLength(1)
})
test('read-only role has evidence and progress without write actions', async ({ page }) => {
  const state = await fixture(page, true)
  const d = await open(page)
  await expect(d.getByRole('button', { name: '无需派修', exact: true })).toHaveCount(0)
  await expect(d.getByRole('link', { name: '安排维修', exact: true })).toHaveCount(0)
  await expect(d.getByText('更多操作', { exact: true })).toHaveCount(0)
  expect(state.writes).toEqual([])
})
test('AI context is verified without starting a model run on navigation', async ({ page }) => {
  const state = await fixture(page)
  const d = await open(page)
  await d.getByRole('link', { name: 'AI 辅助分析' }).click()
  await expect(page).toHaveURL(/assistant\?issueKey=/)
  await expect(page.locator('.agent-context-chip')).toContainText('异常 · 入口设备通信异常')
  expect(state.writes).toEqual([])
})

test('foreground updates pause for an open drawer and hidden tabs; failed reads preserve visible records', async ({
  page,
}) => {
  await page.clock.install()
  const state = await fixture(page)
  const reads = () => state.requests.filter((p) => p.startsWith('/issues?')).length
  const first = reads()
  await page.clock.fastForward(16000)
  await expect.poll(reads).toBeGreaterThan(first)
  const dialog = await open(page)
  const opened = reads()
  await page.clock.fastForward(30000)
  expect(reads()).toBe(opened)
  await dialog.getByRole('button', { name: '关闭详情' }).click()
  await expect(dialog).toHaveCount(0)
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: true })
    document.dispatchEvent(new Event('visibilitychange'))
  })
  const hidden = reads()
  await page.clock.fastForward(30000)
  expect(reads()).toBe(hidden)
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, value: false })
    document.dispatchEvent(new Event('visibilitychange'))
  })
  await expect.poll(reads).toBeGreaterThan(hidden)
  state.readFailure = true
  await page.getByRole('button', { name: '刷新异常', exact: true }).click()
  await expect(page.locator('.issue-table tbody tr')).toHaveCount(1)
  await expect(page.locator('.read-state.warning')).toContainText('异常列表暂不可用')
  expect(state.writes).toEqual([])
})
