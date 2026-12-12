import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError } from './api'
import { session } from './session'
import { allowed, loadMe } from './video'
import {
  activeRun,
  cancelRun,
  conversations,
  createConversation,
  getRun,
  history,
  sendMessage,
  toolLabels,
  type AgentRun,
  type ChatMessage,
  type Conversation,
} from './agentChat'
import type { AgentEvent } from './agentStream'

interface Pending {
  owner: string
  conversationId: string
  key: string
  runId?: string
}
export interface AgentProgress {
  callId: string
  label: string
  status: string
  durationMs?: number
  evidenceCount?: number
}
const pendingKey = 'capyiot.agent.pending'

export function useAgentChat() {
  const route = useRoute(),
    router = useRouter()
  const id = computed(() => String(route.params.conversationId ?? ''))
  const list = ref<Conversation[]>([]),
    total = ref(0),
    listPage = ref(1)
  const messages = ref<ChatMessage[]>([]),
    runs = ref<Record<string, AgentRun>>({})
  const input = ref(''),
    error = ref(''),
    notice = ref(''),
    loading = ref(false),
    sending = ref(false),
    stopping = ref(false),
    reconciling = ref(false),
    creating = ref(false),
    loadingOlder = ref(false)
  const progress = ref<AgentProgress[]>([]),
    phase = ref(''),
    currentRunId = ref(''),
    hasOlder = ref(false),
    authEpoch = ref(0)
  const runSteps = ref<Record<string, AgentProgress[]>>({})
  const authorized = ref(false)
  const canUse = computed(() => authorized.value && allowed('agent.use').value)
  const blocked = computed(
    () =>
      sending.value ||
      stopping.value ||
      reconciling.value ||
      creating.value ||
      loading.value ||
      Object.values(runs.value).some((run) => activeRun(run.status)),
  )
  let generation = 0,
    adopting = '',
    stream: AbortController | undefined,
    reading: AbortController | undefined,
    poll: ReturnType<typeof setTimeout> | undefined,
    pollCount = 0,
    disposed = false
  let answerFragment = '',
    answerLookup: Promise<AgentRun | null> | undefined
  const retry = ref<{ content: string; key: string; conversationId: string }>()
  const owner = () => session.value?.user.userId ?? ''
  const remember = (value: Pending) => sessionStorage.setItem(pendingKey, JSON.stringify(value))
  function pending(): Pending | null {
    try {
      const value = JSON.parse(sessionStorage.getItem(pendingKey) ?? 'null') as Pending | null
      return value?.owner === owner() ? value : null
    } catch {
      return null
    }
  }
  function forget(run?: AgentRun) {
    const saved = pending()
    if (!run || saved?.runId === run.runId || saved?.key === run.requestKey)
      sessionStorage.removeItem(pendingKey)
    if (!run || retry.value?.key === run.requestKey || saved?.runId === run.runId)
      retry.value = undefined
  }
  function clearViews() {
    messages.value = []
    runs.value = {}
    progress.value = []
    runSteps.value = {}
    currentRunId.value = ''
    ++authEpoch.value
  }
  async function loadList(more = false) {
    const currentOwner = owner(),
      page = more ? listPage.value + 1 : 1
    const result = await conversations(page)
    if (disposed || owner() !== currentOwner) return
    list.value = more ? [...list.value, ...result.items] : result.items
    total.value = result.total
    listPage.value = page
  }
  function updateRun(run: AgentRun) {
    if (run.conversationId !== id.value) return
    runs.value[run.runId] = run
    if (!activeRun(run.status)) forget(run)
  }
  function startPoll(runId: string) {
    clearTimeout(poll)
    if (pollCount++ >= 90) {
      notice.value = '暂未获得最终状态，请刷新对话核对。系统不会自动重发。'
      return
    }
    poll = setTimeout(async () => {
      if (disposed || !navigator.onLine) return
      const current = generation
      try {
        const run = await getRun(runId)
        if (current !== generation || !activeRun(runs.value[runId]?.status ?? '')) return
        updateRun(run)
        if (activeRun(run.status)) startPoll(runId)
        else await reload()
      } catch (e) {
        if (current === generation) {
          notice.value = '状态查询未完成，请恢复连接后刷新对话。'
          if (e instanceof ApiError && [401, 403, 404].includes(e.status)) {
            clearViews()
            error.value = e.message
          }
        }
      }
    }, 1500)
  }
  async function reload(older = false) {
    if (!id.value || !canUse.value) return
    const current = generation,
      conversationId = id.value
    reading?.abort()
    reading = new AbortController()
    if (older) loadingOlder.value = true
    else loading.value = true
    try {
      const first = messages.value.find((message) => message.messageSeq > 0)?.messageSeq
      const page = await history(
        conversationId,
        older ? first : undefined,
        AbortSignal.any([reading.signal, AbortSignal.timeout(30000)]),
      )
      if (current !== generation || id.value !== conversationId) return
      const combined = older
        ? [
            ...page.messages,
            ...messages.value.filter(
              (message) => !page.messages.some((item) => item.messageId === message.messageId),
            ),
          ]
        : page.messages
      messages.value = combined.sort((a, b) => a.messageSeq - b.messageSeq)
      const saved = pending()
      if (!older) runs.value = {}
      for (const message of page.messages) if (message.run) updateRun(message.run)
      hasOlder.value = page.hasMoreBefore
      error.value = ''
      if (saved?.conversationId === conversationId) {
        const matched = Object.values(runs.value).find(
          (run) => run.runId === saved.runId || run.requestKey === saved.key,
        )
        if (matched) {
          currentRunId.value = matched.runId
          if (!activeRun(matched.status)) {
            forget(matched)
            notice.value = ''
          }
        } else if (saved.runId) {
          const run = await getRun(saved.runId)
          if (current !== generation) return
          updateRun(run)
          currentRunId.value = run.runId
        } else
          notice.value = '上次消息的受理状态尚未核实。请刷新或查看更早记录核对，系统不会自动重发。'
      }
      const active = Object.values(runs.value).find((run) => activeRun(run.status))
      if (active && !sending.value) {
        currentRunId.value = active.runId
        startPoll(active.runId)
      }
    } catch (e) {
      if (current === generation) {
        clearViews()
        error.value = (e as Error).message
      }
    } finally {
      if (current === generation) {
        loading.value = false
        loadingOlder.value = false
      }
    }
  }
  function receive(event: AgentEvent) {
    currentRunId.value = event.runId
    const saved = pending()
    if (saved?.conversationId === id.value) remember({ ...saved, runId: event.runId })
    if (event.name === 'run.started') {
      phase.value = '已受理，正在查询当前可见的数据'
      const row = [...messages.value]
        .reverse()
        .find((message) => message.messageId.startsWith('pending-'))
      if (row) row.runId = event.runId
      runs.value[event.runId] = {
        runId: event.runId,
        requestKey: saved?.key ?? null,
        conversationId: id.value,
        status: 'RUNNING',
        startedAt: new Date().toISOString(),
        finishedAt: null,
        answerMessageId: null,
        answer: null,
        toolCallCount: 0,
        draftId: null,
        executionStatus: 'NOT_EXECUTED',
        errorCode: null,
        version: 0,
        contentStatus: 'VISIBLE',
        evidenceReferences: [],
      }
    }
    if (event.name === 'step.started') phase.value = '正在核查业务证据'
    if (event.name === 'tool.started' || event.name === 'tool.completed') {
      const callId = String(event.data.toolCallId ?? ''),
        name = String(event.data.toolName ?? '')
      if (!/^[A-Za-z0-9_-]{1,64}$/.test(callId)) return
      const row = {
        callId,
        label: toolLabels[name] ?? '查询业务证据',
        status: event.name === 'tool.started' ? 'STARTED' : String(event.data.status ?? 'FAILED'),
        durationMs:
          typeof event.data.durationMs === 'number' && event.data.durationMs >= 0
            ? event.data.durationMs
            : undefined,
        evidenceCount:
          typeof event.data.evidenceCount === 'number' &&
          Number.isSafeInteger(event.data.evidenceCount) &&
          event.data.evidenceCount >= 0
            ? event.data.evidenceCount
            : undefined,
      }
      const old = progress.value.findIndex((item) => item.callId === callId)
      if (old < 0 && progress.value.length < 20) progress.value.push(row)
      else if (old >= 0) progress.value[old] = row
      runSteps.value[event.runId] = [...progress.value]
      const active = progress.value.find((step) => step.status === 'STARTED')
      phase.value = active ? '正在' + active.label : '正在整理查询结果'
    }
    if (event.name === 'answer.delta') {
      if (
        typeof event.data.contentDelta !== 'string' ||
        answerFragment.length + event.data.contentDelta.length > 128000
      ) {
        stream?.abort()
        notice.value = '回答片段格式异常，请核对保存状态。'
        return
      }
      answerFragment += event.data.contentDelta
      phase.value = '已收到回答，正在核查引用与最终状态'
      // Render only the current-authorized persisted answer; never raw provider JSON/reasoning.
      const current = generation,
        epoch = authEpoch.value
      if (!answerLookup)
        answerLookup = getRun(event.runId)
          .then((run) => {
            if (current === generation && epoch === authEpoch.value) {
              updateRun(run)
              return run
            }
            return null
          })
          .catch(() => null)
    }
    if (event.name === 'draft.ready') phase.value = '草稿已准备，等待你审阅确认'
    if (event.name === 'run.failed') notice.value = '本次查询未完成，请核对已保存的结果。'
    if (event.name === 'run.cancelled') notice.value = '本次查询已停止，已保存的记录和草稿会保留。'
  }
  async function submit(
    content: string = input.value.trim(),
    key: string = crypto.randomUUID(),
    conversationTitle?: string,
  ) {
    if (!content || content.length > 12000 || blocked.value || !canUse.value) return
    error.value = ''
    notice.value = ''
    progress.value = []
    answerFragment = ''
    answerLookup = undefined
    phase.value = '正在提交消息'
    currentRunId.value = ''
    pollCount = 0
    if (!id.value) {
      creating.value = true
      try {
        const conversation = await createConversation((conversationTitle ?? content).slice(0, 60))
        adopting = conversation.conversationId
        await router.replace('/assistant/' + conversation.conversationId)
        void loadList().catch(() => {})
      } catch (e) {
        error.value = (e as Error).message
        return
      } finally {
        creating.value = false
      }
    }
    const conversationId = id.value,
      current = generation
    const saved = pending()
    if (saved && saved.conversationId === conversationId && saved.key !== key) {
      error.value = '上次消息状态尚未核实，请先刷新对话核对。'
      return
    }
    retry.value = { content, key, conversationId }
    remember({ owner: owner(), conversationId, key })
    sending.value = true
    input.value = ''
    const controller = new AbortController()
    stream = controller
    const optimistic: ChatMessage = {
      messageId: 'pending-' + key,
      messageSeq: (messages.value.at(-1)?.messageSeq ?? 0) + 1,
      role: 'USER',
      content,
      contentStatus: 'AVAILABLE',
      createdAt: new Date().toISOString(),
      runId: null,
      run: null,
    }
    messages.value.push(optimistic)
    try {
      const replay = await sendMessage(conversationId, content, key, controller.signal, (event) => {
        if (current === generation) receive(event)
      })
      if (current !== generation) return
      if (replay) {
        currentRunId.value = replay.runId
        updateRun(replay)
      }
    } catch (e) {
      if (current !== generation) return
      if (e instanceof ApiError && [400, 401, 403, 404].includes(e.status)) {
        forget()
        input.value = content
        error.value = e.message
        if ([401, 403].includes(e.status)) clearViews()
      } else {
        if (
          !stopping.value &&
          (!currentRunId.value || activeRun(runs.value[currentRunId.value]?.status ?? ''))
        )
          notice.value = controller.signal.aborted
            ? '订阅中断，服务端结果待核对。系统不会自动重发。'
            : '消息连接中断，请核对已保存状态。系统不会自动重发。'
        if (e instanceof ApiError && typeof e.details.existingRunId === 'string')
          currentRunId.value = e.details.existingRunId
      }
    } finally {
      if (current === generation) {
        const submissionError = error.value
        reconciling.value = true
        sending.value = false
        stream = undefined
        if (currentRunId.value) {
          try {
            const run = (await answerLookup) ?? (await getRun(currentRunId.value))
            if (current === generation) {
              updateRun(run)
              if (activeRun(run.status)) startPoll(run.runId)
              else notice.value = ''
            }
          } catch {
            notice.value = '运行结果暂不可查询，请恢复连接后刷新对话。'
          }
        }
        if (current === generation) {
          await reload()
          if (current === generation) {
            reconciling.value = false
            if (submissionError) error.value = submissionError
            void loadList().catch(() => {})
          }
        }
      }
    }
  }
  async function retryMessage() {
    if (retry.value?.conversationId === id.value && !input.value.trim())
      await submit(retry.value.content, retry.value.key)
  }
  async function stop() {
    const runId = currentRunId.value,
      current = generation
    if (!runId || stopping.value || !activeRun(runs.value[runId]?.status ?? '')) return
    stopping.value = true
    clearTimeout(poll)
    try {
      const result = await cancelRun(runId)
      if (current !== generation) return
      if (result.runId !== runId || result.conversationId !== id.value) throw new Error()
      updateRun(result)
      if (!activeRun(result.status)) {
        stream?.abort()
        notice.value = ''
        if (!sending.value) await reload()
      } else {
        notice.value = '已请求停止，等待服务端确认。'
        if (!sending.value) startPoll(runId)
      }
    } catch {
      if (current !== generation) return
      notice.value = '停止请求未确认，查询可能仍在运行。请刷新对话核对。'
      if (!sending.value) startPoll(runId)
    } finally {
      if (current === generation) stopping.value = false
    }
  }
  async function open() {
    const current = ++generation
    stream?.abort()
    stream = undefined
    reading?.abort()
    clearTimeout(poll)
    sending.value = false
    stopping.value = false
    reconciling.value = false
    phase.value = ''
    loading.value = true
    loadingOlder.value = false
    authorized.value = false
    clearViews()
    error.value = ''
    notice.value = ''
    retry.value = undefined
    pollCount = 0
    input.value = ''
    try {
      await loadMe()
      if (current !== generation) return
      authorized.value = true
      if (!canUse.value) {
        error.value = '当前账号没有使用运维助手的权限'
        return
      }
      await loadList()
      if (current === generation) await reload()
    } catch (e) {
      if (current === generation) error.value = (e as Error).message
    } finally {
      if (current === generation) loading.value = false
    }
  }
  function sessionChanged() {
    ++generation
    stream?.abort()
    reading?.abort()
    forget()
    list.value = []
    authorized.value = false
    clearViews()
    if (session.value) void open()
  }
  function disconnected() {
    if (sending.value) {
      stream?.abort()
      notice.value = '网络已断开，服务端状态待核对。恢复后请刷新对话。'
    }
  }
  function refocus() {
    if (document.hidden || disposed) return
    ++authEpoch.value
    for (const run of Object.values(runs.value)) {
      run.answer = null
      run.evidenceReferences = []
      run.contentStatus = 'RECHECKING'
    }
    if (!sending.value) void reload()
  }
  watch(
    id,
    () => {
      if (adopting && adopting === id.value) {
        adopting = ''
        return
      }
      void open()
    },
    { immediate: true },
  )
  window.addEventListener('capyiot:session-changed', sessionChanged)
  window.addEventListener('offline', disconnected)
  window.addEventListener('online', refocus)
  window.addEventListener('focus', refocus)
  onBeforeUnmount(() => {
    disposed = true
    ++generation
    stream?.abort()
    reading?.abort()
    clearTimeout(poll)
    window.removeEventListener('capyiot:session-changed', sessionChanged)
    window.removeEventListener('offline', disconnected)
    window.removeEventListener('online', refocus)
    window.removeEventListener('focus', refocus)
    clearViews()
  })
  const turns = computed(() =>
    messages.value
      .filter(
        (message) =>
          message.role === 'USER' ||
          !messages.value.some((other) => other.role === 'USER' && other.runId === message.runId),
      )
      .map((message) => ({ message, run: message.runId ? runs.value[message.runId] : null })),
  )
  const canRetry = computed(
    () =>
      !!retry.value && !blocked.value && !currentRunId.value && pending()?.key === retry.value.key,
  )
  return {
    id,
    list,
    total,
    listPage,
    messages,
    runs,
    input,
    error,
    notice,
    loading,
    loadingOlder,
    sending,
    stopping,
    reconciling,
    creating,
    progress,
    runSteps,
    phase,
    currentRunId,
    hasOlder,
    authEpoch,
    canUse,
    canRetry,
    blocked,
    turns,
    loadList,
    reload,
    submit,
    stop,
    retryMessage,
    getRun,
    updateRun,
  }
}
