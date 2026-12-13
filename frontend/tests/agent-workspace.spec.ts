import { expect, test, type Page } from '@playwright/test'
import { resolve } from 'node:path'

async function fixture(
  page: Page,
  options: { count?: number; draft?: boolean; running?: boolean } = {},
) {
  const user = {
    userId: 'fixture-supervisor',
    loginName: 'supervisor',
    displayName: '运维主管',
    roleCodes: ['OPS_SUPERVISOR'],
    authorizationVersion: 1,
    permissionCodes: [
      'agent.use',
      'agent.draft.confirm',
      'workorder.create',
      'device.read',
      'incident.read',
    ],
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
  await page.addInitScript((user) => {
    const saved = {
      accessToken: 'offline-workspace',
      expiresAt: new Date(Date.now() + 600000).toISOString(),
      user,
    }
    sessionStorage.setItem('capyiot.token', saved.accessToken)
    sessionStorage.setItem('capyiot.session', JSON.stringify(saved))
  }, user)
  const stamp = new Date().toISOString()
  const evidence = {
    evidenceId: 'e1',
    summary: '入口交换机存在通信异常',
    retrievedAt: stamp,
    observedAt: null as string | null,
    freshnessStatus: 'FRESH',
    completeness: 'INCOMPLETE',
    toolName: 'get_device_detail',
    sourceObjects: [{ sourceType: 'DEVICE', sourceId: 'sw1' }],
  }
  const makeRun = (n: number) => ({
    runId: 'r' + n,
    conversationId: 'c1',
    requestKey: 'key-' + n,
    status: options.running ? 'RUNNING' : options.draft ? 'WAITING_CONFIRMATION' : 'SUCCEEDED',
    startedAt: stamp,
    finishedAt: options.running ? null : stamp,
    answerMessageId: 'a' + n,
    answer: options.running
      ? null
      : {
          facts: [{ statement: '第 ' + n + ' 次核查：入口设备存在异常', evidenceIds: ['e1'] }],
          inferences: [
            { statement: '共同上游可能影响下游摄像机，根因待确认', evidenceIds: ['e1'] },
          ],
          recommendations: ['检查交换机供电与上联链路'],
          unknowns: ['仍需现场核查'],
        },
    toolCallCount: options.running ? 0 : 1,
    draftId: options.draft ? 'd1' : null,
    executionStatus: 'NOT_EXECUTED',
    errorCode: null,
    version: 1,
    contentStatus: 'VISIBLE',
    evidenceReferences: [evidence],
  })
  const state = {
    runs: Array.from({ length: options.count ?? 1 }, (_, i) => makeRun(i + 1)),
    messagePosts: 0,
    messageKeys: [] as string[],
    cancelFail: false,
    longReply: false,
    decisions: [] as unknown[],
    keys: [] as string[],
    redacted: false,
    conflict: false,
    hold: false,
    release: undefined as (() => void) | undefined,
    titles: [] as string[],
    sent: [] as string[],
    reads: [] as string[],
  }
  const draft = {
    draftId: 'd1',
    runId: 'r1',
    revision: 2,
    contentHash: 'a'.repeat(64),
    status: 'PENDING_CONFIRMATION',
    expiresAt: new Date(Date.now() + 600000).toISOString(),
    confirmedAt: null,
    evidenceStatus: 'VERIFIED',
    summary: '入口设备通信检修',
    payload: {
      sourceType: 'INCIDENT',
      incidentId: 'i1',
      title: '入口设备通信检修',
      description: '检查交换机供电与上联链路',
      workCategory: '设备维修',
      priority: 'P2',
      priorityReason: null,
      expectedResult: '通信恢复正常',
      deviceItems: [{ deviceId: 'sw1', deviceRole: 'MAIN', issueDescription: '通信异常' }],
    },
    devices: [
      { deviceId: 'sw1', name: '入口接入交换机', assetCode: 'SW-001', deviceType: 'SWITCH' },
    ],
    relatedEvidenceReferences: [evidence],
    execution: null as null | {
      executionId: string
      status: string
      workOrderId: string
      workOrderNo: string
      errorCode: null
    },
  }
  const conversation = {
    conversationId: 'c1',
    title: '入口设备离线排查',
    status: 'ACTIVE',
    createdAt: stamp,
    lastMessageAt: stamp,
  }
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname.replace('/api/v1', '')
    const ok = (data: unknown, status = 200) =>
      route.fulfill({ status, json: { code: 'OK', data } })
    if (request.method() === 'GET') state.reads.push(path + url.search)
    if (path === '/auth/me') return ok(user)
    if (path === '/health') return ok({ status: 'UP' })
    if (path === '/agent/conversations' && request.method() === 'POST') {
      state.titles.push(request.postDataJSON().title)
      return ok(conversation, 201)
    }
    if (path === '/agent/conversations')
      return ok({ items: [conversation], total: 1, page: 1, size: 20 })
    if (path.endsWith('/messages')) {
      state.messagePosts++
      state.messageKeys.push(request.headers()['idempotency-key']!)
      state.sent.push(request.postDataJSON().content)
      const run = makeRun(state.runs.length + 1)
      run.requestKey = request.headers()['idempotency-key']!
      if (state.longReply && run.answer)
        run.answer.facts[0]!.statement = '已保存的设备记录。'.repeat(180)
      if (state.sent.at(-1) === '帮我安排维修') {
        run.status = 'WAITING_CONFIRMATION'
        run.draftId = draft.draftId
        draft.runId = run.runId
      }
      state.runs.push(run)
      const frames = [
        ['run.started', {}],
        [
          'tool.started',
          { toolCallId: 'call1', toolName: 'get_device_detail', thinking: 'hidden-reasoning' },
        ],
        [
          'tool.completed',
          {
            toolCallId: 'call1',
            toolName: 'get_device_detail',
            status: 'SUCCEEDED',
            durationMs: 32,
            evidenceCount: 1,
          },
        ],
        ['run.completed', { status: run.status }],
      ]
      return route.fulfill({
        contentType: 'text/event-stream',
        body: frames
          .map(
            ([name, data], i) =>
              `id: ${i + 1}\nevent: ${name}\ndata: ${JSON.stringify({ runId: run.runId, seq: i + 1, ...(data as object) })}\n\n`,
          )
          .join(''),
      })
    }
    if (path.startsWith('/agent/runs/')) {
      const run = state.runs.find((item) => item.runId === path.split('/')[3])!
      if (path.endsWith('/cancel')) {
        if (state.cancelFail) return route.fulfill({ status: 503, json: { code: 'UNAVAILABLE' } })
        run.status = 'CANCELLED'
        run.answer = null
      }
      return ok(run)
    }
    if (path === '/agent/conversations/c1')
      return ok({
        ...conversation,
        messages: state.runs.flatMap((item, i) => {
          const run = structuredClone(item)
          if (state.redacted) {
            run.contentStatus = 'REDACTED_BY_CURRENT_AUTHORIZATION'
            run.answer = null
            run.evidenceReferences = []
          }
          return [
            {
              messageId: 'u' + i,
              messageSeq: i * 2 + 1,
              role: 'USER',
              content: state.sent[state.messageKeys.indexOf(run.requestKey)] ?? '核查入口设备 ' + i,
              contentStatus: 'AVAILABLE',
              createdAt: stamp,
              runId: run.runId,
              run,
            },
            {
              messageId: 'a' + i,
              messageSeq: i * 2 + 2,
              role: 'ASSISTANT',
              content: null,
              contentStatus: run.contentStatus,
              createdAt: stamp,
              runId: run.runId,
              run,
            },
          ]
        }),
        hasMoreBefore: false,
      })
    if (path.startsWith('/agent/drafts/d1')) {
      if (request.method() === 'POST') {
        state.decisions.push(request.postDataJSON())
        state.keys.push(request.headers()['idempotency-key']!)
        if (state.hold) await new Promise<void>((resolve) => (state.release = resolve))
        if (state.conflict)
          return route.fulfill({
            status: 409,
            json: { code: 'DRAFT_REVISION_MISMATCH', message: '草稿版本已变化，请重新审阅' },
          })
        draft.status = 'EXECUTED'
        draft.execution = {
          executionId: 'exec1',
          status: 'SUCCEEDED',
          workOrderId: '1',
          workOrderNo: 'WO-001',
          errorCode: null,
        }
      }
      return ok(draft)
    }
    if (path.startsWith('/issues/')) return ok({ title: '入口设备通信异常', nativeStatus: 'OPEN' })
    return ok([])
  })
  return { state, draft }
}

test('长调查保留判断、建议和疑点，展开事实后仍能查原始引用', async ({ page }) => {
  const { state } = await fixture(page)
  state.runs[0]!.answer!.facts = Array.from({ length: 7 }, (_, index) => ({
    statement: '核查点位 ' + (index + 1),
    evidenceIds: ['e1'],
  }))
  await page.goto('/assistant/c1')
  const answer = page.locator('.agent-answer')
  const toggle = answer.getByRole('button', { name: /展开其余 5 条核查记录/ })
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await expect(answer.getByText('核查点位 7', { exact: true })).toHaveCount(0)
  await expect(answer.locator('.agent-assessment')).toContainText('根因待确认')
  await expect(answer).toContainText('检查交换机供电与上联链路')
  await expect(answer).toContainText('仍需现场核查')
  await toggle.click()
  await expect(answer).toContainText('核查点位 7')
  await answer.locator('li').filter({ hasText: '核查点位 7' }).getByRole('button').click()
  await expect(page.locator('.agent-evidence-list [aria-current=true]')).toHaveCount(1)
})

test('建单后不再把拟单时的操作提示当作当前建议', async ({ page }) => {
  const { state } = await fixture(page, { draft: true })
  const run = state.runs[0]!
  run.answer!.recommendations = ['请核对设备、内容和版本后再确认。']
  await page.goto('/assistant/c1')
  const advice = page.getByText('请核对设备、内容和版本后再确认。')
  await expect(advice).toBeVisible()
  run.executionStatus = 'RECONCILIATION_REQUIRED'
  await page.reload()
  await expect(page.getByRole('log')).toContainText('执行结果待核对')
  await expect(advice).not.toBeVisible()
  await expect(page.getByRole('log')).not.toContainText('正式工单已创建')
  run.executionStatus = 'SUCCEEDED'
  await page.reload()
  await expect(page.getByRole('log')).toContainText('正式工单已创建')
  await expect(advice).not.toBeVisible()
  await page.getByText('查看拟单时的建议').click()
  await expect(advice).toBeVisible()
  expect(state.decisions).toEqual([])
})

test('已保存草稿后模型总结失败，历史记录仍可审阅且不自动提交', async ({ page }) => {
  const { state } = await fixture(page, { draft: true })
  const run = state.runs[0]!
  Object.assign(run, {
    status: 'FAILED',
    answer: null,
    answerMessageId: null,
    errorCode: 'MODEL_INVALID_OUTPUT',
    evidenceReferences: [],
  })
  await page.goto('/assistant/c1')
  const activity = page.locator('.agent-activity summary')
  await expect(activity).toContainText('草稿已保存，未能生成有效总结')
  await expect(page.getByRole('log')).not.toContainText(/查询失败|没有返回结果|已有执行回执/)
  const result = page.getByRole('button', { name: /查看草稿/ })
  await expect(result).toContainText('暂无建单回执')
  await expect(page.getByRole('button', { name: '重新生成' })).toHaveCount(0)
  await result.click()
  await expect(page.getByRole('button', { name: '确认创建正式工单', exact: true })).toBeDisabled()
  expect(state.decisions).toEqual([])
  expect(state.messagePosts).toBe(0)
  run.executionStatus = 'SUCCEEDED'
  await page.reload()
  await expect(activity).toContainText('未能生成有效总结')
  await expect(result).toContainText('已有执行回执')
  state.redacted = true
  await page.reload()
  await expect(page.getByText(/历史回答与引用已隐藏/)).toBeVisible()
  await expect(result).toHaveCount(0)
  await expect(page.getByRole('log')).not.toContainText(/草稿已保存|已有执行回执|没有返回结果/)
})

test('草稿保存后等待回答超时，仍按执行状态展示工单进度', async ({ page }) => {
  const { state } = await fixture(page, { draft: true })
  Object.assign(state.runs[0]!, {
    status: 'TIMED_OUT',
    answer: null,
    executionStatus: 'RECONCILIATION_REQUIRED',
  })
  await page.goto('/assistant/c1')
  await expect(page.locator('.agent-activity summary')).toContainText('草稿已保存，回答生成超时')
  await expect(page.getByRole('button', { name: /查看草稿/ })).toContainText('执行结果待核对')
  await expect(page.getByRole('log')).not.toContainText(/没有返回结果|已有执行回执/)
})

test('复核后的设备名称仅作文本显示，详情仍按原 ID 跳转', async ({ page }) => {
  const { state } = await fixture(page)
  const id = '12129acb-446f-4a84-80d8-0ef98b2bfc53'
  const run = state.runs[0]!
  Object.assign(run.evidenceReferences[0]!.sourceObjects[0]!, {
    sourceId: id,
    currentName: '南门 <em>入口</em>',
  })
  run.answer!.facts[0]!.statement = '设备 ' + id + ' 连接异常。'
  await page.goto('/assistant/c1')
  const card = page.locator('.agent-objects a')
  await expect(card).toContainText('南门 <em>入口</em>')
  await expect(card).toHaveAttribute('href', '/devices?id=' + id)
  await expect(page.locator('.agent-markdown').first()).toContainText('12129acb…')
  await expect(page.locator('.agent-answer em')).toHaveCount(0)
})

test('已核实的 UUID 仅在正文与卡片缩写，链接、代码、来源和复制保留全号', async ({ page }) => {
  const { state } = await fixture(page)
  const id = '8512dbec-446f-4a84-80d8-0ef98b2bfc53'
  const run = state.runs[0]!
  run.evidenceReferences[0]!.sourceObjects[0]!.sourceId = id
  run.answer!.facts[0]!.statement =
    '设备 ' + id + ' 连接异常。 `' + id + '` https://example.invalid/' + id
  await page.addInitScript(() =>
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: async (text: string) => sessionStorage.setItem('copied', text) },
    }),
  )
  await page.goto('/assistant/c1')
  const body = page.locator('.agent-markdown').first()
  await expect(body.locator('span[title]')).toHaveText('8512dbec…')
  await expect(body.locator('span[title]')).toHaveAttribute('title', id)
  await expect(body.locator('code')).toHaveText(id)
  await expect(body).toContainText('https://example.invalid/' + id)
  const card = page.locator('.agent-objects a')
  await expect(card).toHaveText('设备 8512dbec…')
  await expect(card).toHaveAttribute('title', '设备 ' + id)
  await expect(card).toHaveAttribute('href', '/devices?id=' + id)
  await page.getByRole('button', { name: '复制回答' }).click()
  expect(await page.evaluate(() => sessionStorage.getItem('copied'))).toContain(
    '设备 ' + id + ' 连接异常',
  )
  await page.getByRole('button', { name: '查看证据 1' }).first().click()
  await expect(page.locator('.agent-evidence-links a')).toHaveAttribute('title', '设备 ' + id)
})

test.describe('回答中的观测时间', () => {
  test.use({ timezoneId: 'Asia/Shanghai' })

  test('正文按本地时区显示，原文、代码、链接和无效日期保持不变', async ({ page }) => {
    const { state } = await fixture(page)
    const utc = '2026-12-12T19:33:58.537000Z'
    const invalid = '2026-02-29T12:00:00Z'
    const url = 'https://example.invalid/r?at=' + utc
    const original = `截至${utc}的记录，**2024-02-29T00:00:00Z**。 \`${utc}\` ${url} ${invalid} key-${utc}`
    state.runs[0]!.answer!.facts[0]!.statement = original
    await page.addInitScript(() =>
      Object.defineProperty(navigator, 'clipboard', {
        value: { writeText: async (text: string) => sessionStorage.setItem('copied', text) },
      }),
    )
    await page.goto('/assistant/c1')
    const body = page.locator('.agent-markdown').first()
    await expect(body.locator('time')).toHaveText([
      '2026-12-13 03:33:58 UTC+08:00',
      '2024-02-29 08:00:00 UTC+08:00',
    ])
    await expect(body.locator('time').first()).toHaveAttribute('datetime', utc)
    await expect(body.locator('time').first()).toHaveAttribute('title', utc)
    await expect(body.locator('code')).toHaveText(utc)
    for (const literal of [url, invalid, 'key-' + utc]) await expect(body).toContainText(literal)
    await page.getByRole('button', { name: '复制回答' }).click()
    expect(await page.evaluate(() => sessionStorage.getItem('copied'))).toContain(original)
  })
})

test('超时后重新生成使用新的请求号，并保留上次问题与结果', async ({ page }) => {
  const { state } = await fixture(page)
  state.runs[0]!.status = 'TIMED_OUT'
  state.runs[0]!.answer = null
  await page.goto('/assistant/c1')
  await expect(page.getByText(/查询超时，请缩小设备范围/)).toBeVisible()
  await page.getByRole('button', { name: '重新生成' }).click()
  await expect(page.locator('.agent-answer')).toContainText('第 2 次核查')
  await page.getByRole('button', { name: '重新生成' }).click()
  await expect(page.locator('.agent-turn')).toHaveCount(3)
  expect(state.sent).toEqual(['核查入口设备 0', '核查入口设备 0'])
  expect(new Set([...state.messageKeys, 'key-1']).size).toBe(3)
  expect(state.decisions).toEqual([])
})

test('停止请求未获确认时保留运行状态，收到取消回执后才显示已停止', async ({ page }) => {
  const { state } = await fixture(page, { running: true })
  state.cancelFail = true
  await page.goto('/assistant/c1')
  const stop = page.getByRole('button', { name: '停止查询' })
  await stop.click()
  await expect(page.getByText(/停止请求未确认/)).toBeVisible()
  await expect(page.getByText('已停止', { exact: true })).toHaveCount(0)
  state.cancelFail = false
  await stop.click()
  await expect(page.getByText('已停止', { exact: true })).toBeVisible()
  expect(state.messagePosts).toBe(0)
})

test('受理前断网不会自动重发，主动重试复用原请求号', async ({ page }) => {
  const { state } = await fixture(page, { count: 0 })
  const keys: string[] = []
  await page.route('**/api/v1/agent/conversations/c1/messages', async (route) => {
    keys.push(route.request().headers()['idempotency-key']!)
    if (keys.length === 1) return route.abort()
    await route.fallback()
  })
  await page.goto('/assistant/c1')
  await page.getByLabel('运维问题', { exact: true }).fill('核对设备')
  await page.getByRole('button', { name: '发送消息', exact: true }).click()
  const retry = page.getByRole('button', { name: '重新发送' })
  await expect(retry).toBeVisible()
  expect(keys).toHaveLength(1)
  await retry.click()
  await expect(page.locator('.agent-answer')).toContainText('第 1 次核查')
  expect(keys[0]).toBeTruthy()
  expect(keys).toEqual([keys[0], keys[0]])
  expect(state.sent).toEqual(['核对设备'])
})

test('小屏按标题选回原会话后继续追问，维修请求只进入草稿审阅', async ({ page }) => {
  const { state } = await fixture(page)
  state.runs[0]!.answer!.facts[0]!.statement = '1. 北门摄像机\n2. 入口接入交换机'
  Object.assign(state.runs[0]!.evidenceReferences[0]!, {
    sourceObjects: ['sw1', 'cam1', 'unused'].map((sourceId) => ({
      sourceType: 'DEVICE',
      sourceId,
    })),
    displayOrder: [
      { subjectId: 'sw1', position: 2 },
      { subjectId: 'cam1', position: 0 },
      { subjectId: 'sw1', position: 1 },
      { subjectId: 'unknown', position: 3 },
    ],
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/assistant')
  await page.getByRole('button', { name: '查看历史对话' }).click()
  const filter = page.getByLabel('搜索已加载的对话')
  await filter.fill('不存在的标题')
  await expect(page.getByText('已加载的对话中没有匹配标题')).toBeVisible()
  await filter.fill('入口')
  await page.getByRole('link', { name: /入口设备离线排查/ }).click()
  await expect(page.locator('.agent-markdown li')).toHaveCount(2)
  await expect(page.locator('.agent-objects a')).toHaveText(['设备 cam1', '设备 sw1'])
  for (const question of ['第二台呢', '帮我安排维修']) {
    await page.getByLabel('运维问题', { exact: true }).fill(question)
    await page.getByRole('button', { name: '发送消息', exact: true }).click()
    await expect(page.getByRole('log')).toContainText(question)
  }
  await page.getByRole('button', { name: /查看草稿/ }).click()
  await expect(page.getByRole('button', { name: '确认创建正式工单', exact: true })).toBeDisabled()
  expect(state.sent).toEqual(['第二台呢', '帮我安排维修'])
  expect(state.titles).toEqual([])
  expect(state.decisions).toEqual([])
  await expect(page).toHaveURL(/\/assistant\/c1$/)
})

test('新收到的长答复从开头读起，不直接跳到回答末尾', async ({ page }) => {
  const { state } = await fixture(page)
  state.longReply = true
  await page.goto('/assistant/c1')
  await page.getByRole('button', { name: '重新生成' }).click()
  const answer = page.locator('.agent-answer').last()
  await expect(answer).toContainText('已保存的设备记录')
  await expect(page.getByRole('button', { name: '回到最新消息' })).toBeVisible()
  await expect
    .poll(() =>
      answer.evaluate((el) =>
        Math.abs(
          el.getBoundingClientRect().top - el.closest('[role=log]')!.getBoundingClientRect().top,
        ),
      ),
    )
    .toBeLessThan(60)
})

test('核查结果安全显示 Markdown 和对象入口，引用定位到观测记录', async ({ page }) => {
  const { state } = await fixture(page)
  const run = state.runs[0]!
  run.answer!.facts[0]!.statement =
    '**入口交换机** 的 `sw1` 状态异常。\n\n![示例](https://example.invalid/a.png) [跳转](javascript:alert(1))'
  Object.assign(run.evidenceReferences[0]!, {
    observations: [{ kind: 'CONNECTIVITY', subjectId: 'sw1', value: 'OFFLINE', at: run.startedAt }],
  })
  await page.goto('/assistant/c1')
  const body = page.locator('.agent-markdown').first()
  await expect(body.locator('strong')).toHaveText('入口交换机')
  await expect(body.locator('code')).toHaveText('sw1')
  await expect(body.locator('img,a,script')).toHaveCount(0)
  await expect(page.getByRole('link', { name: '设备 sw1' })).toHaveAttribute(
    'href',
    '/devices?id=sw1',
  )
  const citation = page.getByRole('button', { name: '查看证据 1' }).first()
  await citation.click()
  await expect(page.locator('.agent-evidence-list article[aria-current=true]')).toContainText(
    '连接 · 离线',
  )
  await expect(citation).toHaveAttribute('aria-pressed', 'true')
})

test('复制时保留事实对应的编号，浏览器拒绝复制后给出恢复提示', async ({ page }) => {
  await fixture(page)
  await page.addInitScript(() =>
    Object.defineProperty(navigator, 'clipboard', {
      value: {
        writeText: async (text: string) => {
          if (sessionStorage.getItem('copied')) throw new Error('Denied')
          sessionStorage.setItem('copied', text)
        },
      },
    }),
  )
  await page.goto('/assistant/c1')
  await page.getByRole('button', { name: '复制回答' }).click()
  await expect(page.getByRole('button', { name: '已复制回答' })).toBeVisible()
  expect(await page.evaluate(() => sessionStorage.getItem('copied'))).toContain(
    '入口设备存在异常 [1]',
  )
  await page.locator('.agent-copy-button').first().click()
  await expect(page.getByRole('status').filter({ hasText: '复制未完成' })).toBeVisible()
})

test('新对话居中输入，建议只填入，发送后保留真实查询过程', async ({ page }) => {
  const { state } = await fixture(page, { count: 0 })
  await page.goto('/assistant?issueKey=incident:i1')
  await expect(page.getByRole('heading', { name: '今天需要核查什么？' })).toBeVisible()
  await page.getByRole('button', { name: '检查设备状态', exact: true }).click()
  await expect(page.getByLabel('运维问题', { exact: true })).toHaveValue(
    '查看当前园区设备的连接状态',
  )
  expect(state.messagePosts).toBe(0)
  await page.getByRole('button', { name: '发送消息', exact: true }).click()
  await expect(page.getByText('第 1 次核查：入口设备存在异常', { exact: true })).toBeVisible()
  expect(state.messagePosts).toBe(1)
  expect(state.titles).toEqual(['查看当前园区设备的连接状态'])
  expect(state.sent[0]).toContain('[业务定位上下文：异常')
  await expect(page.locator('.agent-activity')).not.toHaveAttribute('open')
  await page.locator('.agent-activity summary').click()
  await expect(page.locator('.agent-activity')).toContainText('核查设备详情')
  await expect(page.locator('.agent-activity')).toContainText('32 ms')
  await expect(page.locator('.agent-activity')).toContainText('1 条证据')
  expect(await page.locator('body').innerText()).not.toContain('hidden-reasoning')
})

test('引用打开证据侧栏并收起历史，Escape 关闭并恢复焦点', async ({ page }) => {
  await fixture(page)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/assistant/c1')
  const citation = page.getByRole('button', { name: '查看证据 1', exact: true }).first()
  await citation.click()
  await expect(page.getByRole('complementary', { name: '运维对话历史' })).toHaveCount(0)
  const pane = page.getByRole('complementary', { name: '查询结果详情' })
  await expect(pane).toContainText('部分记录或字段缺失')
  await expect(pane).toContainText('查询于')
  await expect(pane).not.toContainText('摄像机采样于')
  await expect(pane.getByRole('link', { name: '查看设备', exact: true })).toHaveAttribute(
    'href',
    '/devices?id=sw1',
  )
  await page.keyboard.press('Escape')
  await expect(pane).toHaveCount(0)
  await expect(citation).toBeFocused()
  await page.getByRole('button', { name: '查看历史对话', exact: true }).click()
  await expect(page.getByRole('navigation', { name: '会话列表' })).toBeVisible()
})

test('摄像机采样和查询分开标时，历史证据缺少完整性时不默认完整', async ({ page }) => {
  const { state } = await fixture(page)
  const source = state.runs[0]!.evidenceReferences[0]!
  source.observedAt = '2026-12-05T10:11:12Z'
  source.retrievedAt = '2026-12-05T10:11:19Z'
  source.summary = '入口摄像机收到视频数据，录像仍需核实。'
  source.completeness = 'UNKNOWN'
  await page.goto('/assistant/c1')
  await page.getByRole('button', { name: '查看证据 1', exact: true }).first().click()
  const pane = page.getByRole('complementary', { name: '查询结果详情' })
  await expect(pane.locator('time').first()).toHaveAttribute('datetime', source.observedAt)
  await expect(pane.locator('time').last()).toHaveAttribute('datetime', source.retrievedAt)
  await expect(pane).toContainText('此次查询的完整性未知')
})

test('没有来源与暂时无法复核给出不同提示，均不展示原文和引用', async ({ page }) => {
  const { state } = await fixture(page, { count: 2 })
  state.runs[0]!.contentStatus = 'NO_EVIDENCE'
  state.runs[1]!.contentStatus = 'RECHECK_UNAVAILABLE'
  await page.goto('/assistant/c1')
  await expect(page.getByText(/本次没有取得可复核的证据/)).toBeVisible()
  await expect(page.getByText(/暂时无法复核来源/)).toBeVisible()
  await expect(page.getByText(/入口设备存在异常/)).toHaveCount(0)
  await expect(page.getByRole('button', { name: /查看证据/ })).toHaveCount(0)
})

test('草稿按需审阅，保留版本绑定与焦点重查期间的原确认请求', async ({ page }) => {
  const { state } = await fixture(page, { draft: true })
  await page.goto('/assistant/c1')
  await expect(page.getByRole('region', { name: '工单草稿审阅' })).toHaveCount(0)
  expect(state.decisions).toHaveLength(0)
  await page.getByRole('button', { name: /查看草稿/ }).click()
  const card = page.getByRole('region', { name: '工单草稿审阅' })
  const confirm = card.getByRole('button', { name: '确认创建正式工单', exact: true })
  await expect(confirm).toBeDisabled()
  await card.getByRole('checkbox').check()
  page.once('dialog', (dialog) => dialog.dismiss())
  await page.getByRole('button', { name: '收起结果侧栏' }).click()
  await expect(card.getByRole('checkbox')).toBeChecked()
  state.hold = true
  await confirm.click()
  await expect.poll(() => state.decisions.length).toBe(1)
  await expect(page.getByRole('button', { name: '收起结果侧栏' })).toBeDisabled()
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await expect(card.getByRole('checkbox')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '收起结果侧栏' })).toBeDisabled()
  state.release?.()
  await expect(card.getByRole('link', { name: '查看正式工单 WO-001' })).toBeVisible()
  expect(state.decisions).toEqual([{ draftRevision: 2, contentHash: 'a'.repeat(64) }])
  expect(state.keys[0]).toBeTruthy()
  await expect(page.getByRole('button', { name: '收起结果侧栏' })).toBeEnabled()
})

test('过期版本拒绝后必须重新核查，权限变化清空证据与草稿', async ({ page }) => {
  const { state } = await fixture(page, { draft: true })
  await page.goto('/assistant/c1')
  await page.getByRole('button', { name: /查看草稿/ }).click()
  const card = page.getByRole('region', { name: '工单草稿审阅' })
  await card.getByRole('checkbox').check()
  state.conflict = true
  await card.getByRole('button', { name: '确认创建正式工单', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('草稿版本已变化')
  await expect(card).toHaveCount(0)
  state.redacted = true
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await expect(page.getByText('第 1 次核查：入口设备存在异常', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /查看草稿/ })).toHaveCount(0)
  await expect(page.locator('.agent-result-content')).toContainText('原内容已隐藏')
})

test('阅读旧消息时内容增长不强制滚动，可回到最新消息', async ({ page }) => {
  const { state } = await fixture(page, { count: 8, running: true })
  await page.goto('/assistant/c1')
  await expect(page.locator('.agent-turn')).toHaveCount(8)
  const transcript = page.getByRole('log', { name: '对话记录' })
  await transcript.evaluate((el) => {
    el.scrollTop = 0
  })
  await expect(page.getByRole('button', { name: '回到最新消息' })).toBeVisible()
  state.runs[0]!.status = 'SUCCEEDED'
  state.runs[0]!.answer = {
    facts: [{ statement: '追加的已保存核查结果。'.repeat(100), evidenceIds: ['e1'] }],
    inferences: [],
    recommendations: [],
    unknowns: [],
  }
  await page.getByRole('button', { name: '刷新对话', exact: true }).click()
  await expect(page.locator('.agent-answer').first()).toContainText('追加的已保存核查结果')
  expect(await transcript.evaluate((el) => el.scrollTop)).toBeLessThan(100)
  await page.getByRole('button', { name: '回到最新消息' }).click()
  await expect
    .poll(() => transcript.evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight))
    .toBeLessThan(80)
})

for (const width of [1600, 1440, 1280, 1024]) {
  test(`工作区、来源证据及草稿在 ${width} 桌面宽度下可用`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 })
    await fixture(page, { draft: true })
    await page.goto('/assistant')
    await expect(page.locator('.agent-welcome')).toBeVisible()
    if (width >= 1280) {
      const search = page.getByLabel('搜索已加载的对话')
      await expect(search).toBeVisible()
      await expect(search).toHaveCSS('border-top-width', '0px')
      const icon = await page.locator('.agent-history-filter svg').boundingBox()
      const field = await search.boundingBox()
      expect(Math.abs(icon!.y + icon!.height / 2 - field!.y - field!.height / 2)).toBeLessThan(2)
    }
    if (width === 1440 && process.env.CAPYIOT_SCREENSHOT_DIR)
      await page.screenshot({
        path: resolve(process.env.CAPYIOT_SCREENSHOT_DIR, 'fixture-welcome.png'),
      })
    await page.goto('/assistant/c1')
    await page.getByRole('button', { name: /查看草稿/ }).click()
    await expect(page.getByRole('region', { name: '工单草稿审阅' })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const box = await page.locator('.agent-composer').boundingBox()
    expect(box!.width).toBeGreaterThan(270)
    expect(box!.y + box!.height).toBeLessThanOrEqual(1000)
    const panel = await page.locator('.agent-result-panel').boundingBox()
    expect(panel!.x + panel!.width).toBeLessThanOrEqual(width)
    expect(
      await page
        .locator('.agent-result-content')
        .evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    ).toBe(true)
    if (width === 1440 && process.env.CAPYIOT_SCREENSHOT_DIR)
      await page.screenshot({
        path: resolve(process.env.CAPYIOT_SCREENSHOT_DIR, 'fixture-draft.png'),
      })
  })
}

test('选择建议保留已输入的现场描述，不自动发送', async ({ page }) => {
  const { state } = await fixture(page, { count: 0 })
  await page.goto('/assistant')
  const input = page.getByLabel('运维问题', { exact: true })
  await input.fill('门岗没有画面')
  await page.getByRole('button', { name: '检查设备状态', exact: true }).click()
  await expect(input).toHaveValue('门岗没有画面\n查看当前园区设备的连接状态')
  expect(state.messagePosts).toBe(0)
})
