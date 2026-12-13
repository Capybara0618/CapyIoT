<script setup lang="ts">
import { allowed } from '../video'
import { computed, nextTick, ref, watch } from 'vue'
import ReadState from '../components/ReadState.vue'
import AgentAnswer from '../components/AgentAnswer.vue'
import AgentDraftCard from '../components/AgentDraftCard.vue'
import { activeRun, type AgentRun, type ChatMessage } from '../agentChat'
import { formatTime } from '../domain'
import { useAgentChat } from '../useAgentChat'
import { draftStatus, type AgentDraft } from '../agentDrafts'
import '../agentChat.css'
import { useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import AgentEvidence from '../components/AgentEvidence.vue'
import AgentRunActivity from '../components/AgentRunActivity.vue'
import { useChatScroll } from '../composables/useChatScroll'
import {
  PanelLeft,
  PanelRight,
  Plus,
  RefreshCw,
  FileText,
  MessageSquare,
  Monitor,
  CircleAlert,
  ClipboardList,
  ArrowUp,
  Square,
  X,
  ArrowDown,
  ChevronRight,
  Search,
  RotateCcw,
} from 'lucide-vue-next'
import { core, issuePath, type Device, type Incident, type Order, type Issue } from '../video'
import { requireIdentity } from '../authorization'

const route = useRoute(),
  router = useRouter()
const context = ref<{
  label: string
  type: string
  id: string
  path: string
  caution?: string
} | null>(null)
let contextGeneration = 0
watch(
  () => [
    route.query.deviceId,
    route.query.incidentId,
    route.query.issueKey,
    route.query.workOrderId,
  ],
  async () => {
    const generation = ++contextGeneration
    context.value = null
    const issueKey = String(route.query.issueKey ?? '')
    const id = String(
      route.query.workOrderId ?? route.query.incidentId ?? route.query.deviceId ?? '',
    )
    if (!issueKey && !/^[A-Za-z0-9_-]{1,128}$/.test(id)) return
    try {
      await requireIdentity()
      if (issueKey) {
        if (!/^(anomaly|incident):[A-Za-z0-9_-]{1,64}$/.test(issueKey)) return
        const d = await core<Issue>(issuePath(issueKey))
        if (generation === contextGeneration)
          context.value = {
            label: d.title,
            type: '异常',
            id: issueKey,
            path: '/alarms?issueKey=' + encodeURIComponent(issueKey),
            caution: ['OPEN', 'PROCESSING'].includes(d.nativeStatus)
              ? undefined
              : '该来源尚不允许准备维修草稿；需要派修时先返回异常处理由主管确认。',
          }
      } else if (route.query.workOrderId) {
        const d = await core<Order>('/workorders/' + id)
        if (generation === contextGeneration)
          context.value = {
            label: d.workOrderNo + ' · ' + d.title,
            type: '维修工单',
            id,
            path: '/workorders?id=' + id,
          }
      } else if (route.query.incidentId) {
        const d = await core<Incident>('/incidents/' + id)
        if (generation === contextGeneration)
          context.value = {
            label: d.incidentNo + ' · ' + d.title,
            type: '故障',
            id,
            path: '/alarms?id=' + id,
          }
      } else {
        const d = await core<Device>('/devices/' + id)
        if (generation === contextGeneration)
          context.value = {
            label: d.name + ' · ' + d.assetCode,
            type: '设备',
            id,
            path: '/devices?id=' + id,
          }
      }
    } catch {
      /* Unavailable or unauthorized context is never attached to a model request. */
    }
  },
  { immediate: true },
)

const historyOpen = ref(window.innerWidth >= 1280)
const historySearch = ref('')
const chat = useAgentChat()
const {
  id,
  list,
  total,
  runs,
  input,
  error,
  notice,
  loading,
  loadingOlder,
  sending,
  stopping,
  reconciling,
  runSteps,
  currentRunId,
  phase,
  hasOlder,
  authEpoch,
  canUse,
  canRetry,
  blocked,
  turns,
} = chat
const transcript = ref<HTMLElement | null>(null),
  transcriptContent = ref<HTMLElement | null>(null)
const composer = ref<HTMLTextAreaElement | null>(null),
  inputRegion = ref<HTMLElement | null>(null)
const loadingBacklog = ref(false)
const scroll = useChatScroll(transcript, transcriptContent, loadingBacklog)
watch(
  () => {
    const run = turns.value.at(-1)?.run
    return run?.answer && run.runId === currentRunId.value && !activeRun(run.status)
      ? run.runId
      : null
  },
  (runId) => {
    if (runId) scroll.revealAnswer()
  },
  { flush: 'post' },
)
const panelRunId = ref(''),
  panelTab = ref<'draft' | 'evidence'>('draft'),
  evidenceId = ref(''),
  draftVisited = ref(false)
const panelBusy = ref(false),
  panelDirty = ref(false),
  panelClose = ref<HTMLButtonElement | null>(null)
let panelOrigin: HTMLElement | null = null
const selectedRun = computed(() => {
  const run = runs.value[panelRunId.value]
  return run?.contentStatus === 'VISIBLE' && canUse.value ? run : null
})
const visibleTitle = (value: string) =>
  value.startsWith('[业务定位上下文：') ? '关联事项核查' : value
const title = computed(() =>
  id.value
    ? visibleTitle(list.value.find((item) => item.conversationId === id.value)?.title ?? '运维对话')
    : 'AI 运维助手',
)
const stoppable = computed(
  () => sending.value || Object.values(runs.value).some((run) => activeRun(run.status)),
)
const canStop = computed(
  () => !stopping.value && activeRun(runs.value[currentRunId.value]?.status ?? ''),
)
const regenerateBusy = computed(
  () =>
    blocked.value || !!input.value.trim() || panelBusy.value || panelDirty.value || canRetry.value,
)
async function verifyObject(kind: string, objectId: string) {
  await requireIdentity()
  const path =
    kind === '异常'
      ? issuePath(objectId)
      : kind === '设备'
        ? '/devices/' + objectId
        : kind === '维修工单'
          ? '/workorders/' + objectId
          : '/incidents/' + objectId
  await core(path)
}
function mayRegenerate(message: ChatMessage, run: AgentRun) {
  return (
    message.role === 'USER' &&
    !!message.content &&
    message.contentStatus === 'AVAILABLE' &&
    message.messageId === turns.value.at(-1)?.message.messageId &&
    !run.draftId &&
    run.contentStatus === 'VISIBLE' &&
    !activeRun(run.status)
  )
}
async function regenerate(message: ChatMessage, run: AgentRun) {
  if (
    regenerateBusy.value ||
    !mayRegenerate(message, run) ||
    !message.content ||
    !closePanel(false)
  )
    return
  const original = message.content
  const prefix = userParts(original).context
  if (prefix) {
    const match =
      /^\[业务定位上下文：(设备|异常|故障|维修工单) .*；对象ID=([A-Za-z0-9_:-]+)。/.exec(prefix)
    if (!match) {
      error.value = '无法核对原问题的关联对象，请重新选择后提问。'
      return
    }
    const [, kind, objectId] = match
    try {
      await verifyObject(kind!, objectId!)
    } catch {
      error.value = '原问题的关联对象暂不可见，请重新核查后发送。'
      return
    }
  }
  if (regenerateBusy.value || runs.value[run.runId] !== run || !mayRegenerate(message, run)) return
  scroll.follow()
  await chat.submit(original)
}
const welcome = computed(() => !turns.value.length && !loading.value && !stoppable.value)
watch(welcome, async (value, previous) => {
  if (!previous || value || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const before = inputRegion.value?.getBoundingClientRect().top
  await nextTick()
  const region = inputRegion.value
  if (before !== undefined && region) {
    const delta = before - region.getBoundingClientRect().top
    if (Math.abs(delta) > 24)
      region.animate([{ transform: `translateY(${delta}px)` }, { transform: 'none' }], {
        duration: 220,
        easing: 'cubic-bezier(.2,.7,.2,1)',
      })
  }
})
const examples = [
  { title: '检查设备状态', text: '查看当前园区设备的连接状态', icon: Monitor },
  { title: '分析当前异常', text: '分析当前异常，并区分已核查事实与待确认线索', icon: CircleAlert },
  { title: '查找维修工单', text: '查找尚未完成的维修工单', icon: ClipboardList },
]
const historyGroups = computed(() => {
  const today = new Date(),
    yesterday = new Date()
  yesterday.setDate(today.getDate() - 1)
  return ['今天', '昨天', '更早']
    .map((name) => ({
      name,
      items: list.value.filter((item) => {
        if (
          !visibleTitle(item.title).toLowerCase().includes(historySearch.value.trim().toLowerCase())
        )
          return false
        const date = new Date(item.lastMessageAt ?? item.createdAt).toDateString()
        return (
          (date === today.toDateString()
            ? '今天'
            : date === yesterday.toDateString()
              ? '昨天'
              : '更早') === name
        )
      }),
    }))
    .filter((group) => group.items.length)
})
function mayClosePanel() {
  if (panelBusy.value) return false
  return !panelDirty.value || window.confirm('草稿审阅尚未提交，是否放弃本次勾选和拒绝原因？')
}
function closePanel(restore = true) {
  if (!mayClosePanel()) return false
  panelRunId.value = ''
  panelDirty.value = false
  draftVisited.value = false
  if (restore) void nextTick(() => panelOrigin?.focus({ preventScroll: true }))
  return true
}
async function showResult(run: AgentRun, tab: 'draft' | 'evidence', selectedId = '') {
  if (run.contentStatus !== 'VISIBLE' || !canUse.value || panelBusy.value) return
  if (panelRunId.value !== run.runId && !closePanel(false)) return
  panelOrigin = document.activeElement as HTMLElement
  panelRunId.value = run.runId
  panelTab.value = tab
  evidenceId.value = selectedId
  if (tab === 'draft') draftVisited.value = true
  historyOpen.value = false
  await nextTick()
  panelClose.value?.focus()
}
function toggleHistory() {
  if (!historyOpen.value && !closePanel(false)) return
  historyOpen.value = !historyOpen.value
}
function closeMobileHistory() {
  if (window.innerWidth <= 760) historyOpen.value = false
}
function showDraftTab() {
  panelTab.value = 'draft'
  draftVisited.value = true
}
function leave() {
  if (!canUse.value) return true
  if (chat.creating.value) return false
  if (!mayClosePanel()) return false
  return !input.value.trim() || window.confirm('输入的消息尚未发送，是否离开此对话？')
}
onBeforeRouteLeave(leave)
onBeforeRouteUpdate(
  (to, from) =>
    (chat.creating.value && !from.params.conversationId && !!to.params.conversationId) ||
    to.params.conversationId === from.params.conversationId ||
    leave(),
)
async function refreshChat() {
  if (mayClosePanel()) await chat.reload()
}
async function newConversation() {
  closeMobileHistory()
  if (id.value) await router.push('/assistant')
  else {
    if (!leave()) return
    input.value = ''
    closePanel(false)
  }
  await nextTick()
  composer.value?.focus()
}
async function chooseExample(text: string) {
  const current = input.value.trimEnd()
  if (!current.endsWith(text)) {
    const next = current ? current + '\n' + text : text
    if (next.length > 12000) {
      error.value = '输入内容已达上限，请先精简问题'
      return
    }
    input.value = next
  }
  await nextTick()
  composer.value?.focus()
}
function removeContext() {
  context.value = null
  contextGeneration++
}
function sentScope(content: string | null) {
  const prefix = userParts(content).context
  return prefix.match(/^\[业务定位上下文：(.+?)；对象ID=/)?.[1] ?? '已关联业务对象'
}
function userParts(content: string | null) {
  if (content?.startsWith('[业务定位上下文：')) {
    const split = content.indexOf(']\n\n')
    if (split >= 0) return { text: content.slice(split + 3), context: content.slice(0, split + 1) }
  }
  return { text: content, context: '' }
}
watch(id, () => {
  closeMobileHistory()
  panelRunId.value = ''
  panelDirty.value = false
  panelBusy.value = false
  draftVisited.value = false
  void scroll.reset()
})
watch(canUse, (value) => {
  if (!value) panelRunId.value = ''
})
watch(input, async () => {
  await nextTick()
  if (!composer.value) return
  composer.value.style.height = 'auto'
  composer.value.style.height = Math.min(composer.value.scrollHeight, 160) + 'px'
})
async function loadOlder() {
  if (loadingBacklog.value) return
  const height = transcript.value?.scrollHeight ?? 0
  const top = transcript.value?.scrollTop ?? 0
  loadingBacklog.value = true
  try {
    await chat.reload(true)
    await nextTick()
    if (transcript.value) transcript.value.scrollTop = top + transcript.value.scrollHeight - height
  } finally {
    loadingBacklog.value = false
  }
}
async function draftUpdated(runId: string, draft: AgentDraft) {
  if (['EXECUTED', 'REJECTED', 'FAILED', 'EXPIRED', 'INVALIDATED'].includes(draft.status)) {
    try {
      chat.updateRun(await chat.getRun(runId))
    } catch {
      notice.value = '草稿结果已更新，请刷新对话核对最新权限与状态。'
    }
  }
}
function draftHint(status: string) {
  if (status === 'SUCCEEDED') return '正式工单已创建，已有执行回执'
  if (status === 'NOT_EXECUTED') return '暂无建单回执，请核对草稿内容和状态'
  if (['QUEUED', 'EXECUTING', 'FAILED', 'RECONCILIATION_REQUIRED'].includes(status))
    return draftStatus(status)
  return '查看内容与当前状态'
}
function submitKey(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && !event.isComposing) {
    event.preventDefault()
    void submitWithContext()
  }
}
async function submitWithContext() {
  if (!input.value.trim() || blocked.value || panelBusy.value || panelDirty.value) return
  // Recheck the pinned object under current authority before every explicit send.
  const scope = context.value
  const question = input.value.trim()
  if (scope) {
    try {
      await verifyObject(scope.type, scope.id)
      if (
        scope !== context.value ||
        question !== input.value.trim() ||
        panelBusy.value ||
        panelDirty.value
      )
        return
    } catch {
      if (scope !== context.value) return
      context.value = null
      error.value = '原业务上下文已不可见，请重新核查后发送'
      return
    }
  }
  const content =
    (scope
      ? '[业务定位上下文：' +
        scope.type +
        ' ' +
        scope.label +
        '；对象ID=' +
        scope.id +
        '。请重新查询事实，此定位信息不是已核实证据。' +
        (scope.caution ?? '') +
        ']\n\n'
      : '') + input.value.trim()
  if (content.length > 12000) {
    error.value = '包含上下文后的消息超过12000字符，请缩短问题'
    return
  }
  scroll.follow()
  await chat.submit(content, undefined, input.value.trim())
}
</script>

<template>
  <div class="video-page agent-page">
    <header class="agent-workspace-header page-header">
      <div class="agent-heading">
        <button
          class="agent-icon-button"
          :aria-label="historyOpen ? '收起历史对话' : '查看历史对话'"
          :aria-expanded="historyOpen"
          :disabled="panelBusy"
          @click="toggleHistory"
        >
          <PanelLeft :size="18" />
        </button>
        <h1>{{ title }}</h1>
      </div>
      <div class="agent-header-actions">
        <button
          class="agent-icon-button"
          title="刷新对话"
          aria-label="刷新对话"
          :disabled="sending || loading || !id || panelBusy"
          @click="refreshChat()"
        >
          <RefreshCw :size="16" /></button
        ><button v-if="id" class="agent-new-button" :disabled="panelBusy" @click="newConversation">
          <Plus :size="16" />新对话</button
        ><RouterLink
          v-else-if="allowed('agent.draft.confirm').value"
          class="agent-draft-history"
          to="/agent-drafts"
          ><FileText :size="15" />审阅草稿</RouterLink
        >
      </div>
    </header>
    <p v-if="error" class="video-error agent-alert" role="alert">{{ error }}</p>
    <div
      class="agent-chat-layout"
      :class="{ 'with-history': historyOpen, 'with-result': panelRunId }"
    >
      <aside
        v-if="historyOpen"
        class="agent-sessions"
        aria-label="运维对话历史"
        @keydown.esc.prevent="historyOpen = false"
      >
        <button class="agent-new-session" @click="newConversation">
          <Plus :size="15" />新对话
        </button>
        <label class="agent-history-filter"
          ><Search :size="14" aria-hidden="true" /><input
            v-model="historySearch"
            type="search"
            placeholder="搜索对话"
            aria-label="搜索已加载的对话"
        /></label>
        <div class="agent-history-content">
          <nav class="agent-session-list" aria-label="会话列表">
            <section v-for="group in historyGroups" :key="group.name">
              <h2>{{ group.name }}</h2>
              <RouterLink
                v-for="item in group.items"
                :key="item.conversationId"
                :to="'/assistant/' + encodeURIComponent(item.conversationId)"
                :class="{ selected: item.conversationId === id }"
                :aria-current="item.conversationId === id ? 'page' : undefined"
                :title="visibleTitle(item.title)"
                @click="closeMobileHistory"
                ><MessageSquare :size="15" /><span
                  >{{ visibleTitle(item.title)
                  }}<time :datetime="item.lastMessageAt ?? item.createdAt">{{
                    formatTime(item.lastMessageAt ?? item.createdAt)
                  }}</time></span
                ></RouterLink
              >
            </section>
            <p v-if="!list.length && !loading" class="agent-history-empty">暂无历史对话</p>
            <p v-else-if="historySearch && !historyGroups.length" class="agent-history-empty">
              已加载的对话中没有匹配标题
            </p>
          </nav>
          <button
            v-if="list.length < total"
            class="link"
            @click="chat.loadList(true).catch((e) => (error = e.message))"
          >
            加载更多对话
          </button>
        </div>
      </aside>
      <section
        class="agent-conversation"
        :class="{ 'is-welcome': welcome }"
        aria-label="AI运维对话"
      >
        <div v-if="context && !welcome" class="agent-context-row">
          <span class="agent-context-chip"
            ><RouterLink :to="context.path">{{ context.type }} · {{ context.label }}</RouterLink
            ><button aria-label="移除上下文" @click="removeContext"><X :size="13" /></button
          ></span>
        </div>
        <div v-if="welcome" class="agent-welcome">
          <MessageSquare :size="35" :stroke-width="1.6" aria-hidden="true" />
          <h2>今天需要核查什么？</h2>
          <p>选择一台设备或描述故障，查看检测记录和排查建议。</p>
        </div>
        <div
          v-show="!welcome"
          ref="transcript"
          class="agent-transcript"
          role="log"
          aria-label="对话记录"
          @scroll="scroll.scroll"
        >
          <div ref="transcriptContent" class="agent-transcript-content">
            <button
              v-if="hasOlder"
              :disabled="loadingOlder"
              class="agent-load-older"
              @click="loadOlder"
            >
              {{ loadingOlder ? '正在读取…' : '查看更早消息' }}
            </button>
            <ReadState v-if="loading && !turns.length" status="loading" />
            <article
              v-for="turn in turns"
              :key="turn.message.runId || turn.message.messageId"
              class="agent-turn"
            >
              <div v-if="turn.message.role === 'USER'" class="agent-user-message">
                <p>{{ userParts(turn.message.content).text }}</p>
                <p v-if="userParts(turn.message.content).context" class="agent-sent-context">
                  {{ sentScope(turn.message.content) }}
                </p>
              </div>
              <div v-if="turn.run" class="agent-assistant-message" :data-run-id="turn.run.runId">
                <div class="agent-answer-heading">
                  <span class="agent-brand-mark" aria-hidden="true"></span><strong>运维助手</strong>
                  <time :datetime="turn.run.startedAt">{{ formatTime(turn.run.startedAt) }}</time>
                </div>
                <AgentRunActivity
                  :run="turn.run"
                  :steps="runSteps[turn.run.runId] ?? []"
                  :phase="
                    turn.run.runId === currentRunId
                      ? stopping
                        ? '正在确认停止结果'
                        : sending
                          ? phase
                          : undefined
                      : undefined
                  "
                  @evidence="(selected) => showResult(turn.run!, 'evidence', selected)"
                />
                <AgentAnswer
                  v-if="!activeRun(turn.run.status)"
                  :run="turn.run"
                  :regenerate="mayRegenerate(turn.message, turn.run)"
                  :busy="regenerateBusy"
                  :selected="
                    panelRunId === turn.run.runId && panelTab === 'evidence'
                      ? evidenceId
                      : undefined
                  "
                  @regenerate="regenerate(turn.message, turn.run!)"
                  @evidence="(selected) => showResult(turn.run!, 'evidence', selected)"
                />
                <p
                  v-if="
                    turn.run.contentStatus === 'VISIBLE' &&
                    !turn.run.draftId &&
                    !turn.run.answer &&
                    ['FAILED', 'TIMED_OUT'].includes(turn.run.status)
                  "
                  class="video-notice"
                >
                  {{
                    turn.run.status === 'TIMED_OUT'
                      ? '查询超时，请缩小设备范围或时间段。'
                      : '查询未完成，请核对查询范围后重试。'
                  }}
                </p>
                <button
                  v-if="!turn.run.answer && mayRegenerate(turn.message, turn.run)"
                  class="agent-copy-button"
                  :disabled="regenerateBusy"
                  @click="regenerate(turn.message, turn.run)"
                >
                  <RotateCcw :size="14" />重新生成
                </button>
                <p v-if="turn.run.status === 'CANCELLED'" class="video-muted">
                  查询已停止。已保存的证据和草稿仍可按当前权限核查。
                </p>
                <button
                  v-if="turn.run.draftId && turn.run.contentStatus === 'VISIBLE'"
                  class="agent-draft-result"
                  @click="showResult(turn.run, 'draft')"
                >
                  <FileText :size="23" /><span
                    ><strong>维修工单草稿</strong
                    ><small>{{ draftHint(turn.run.executionStatus) }}</small></span
                  ><span class="agent-result-action">查看草稿<ChevronRight :size="15" /></span>
                </button>
              </div>
            </article>
            <div v-if="sending && !currentRunId" class="agent-progress" role="status">
              <span class="action-pending" aria-hidden="true"></span>{{ phase }}
            </div>
          </div>
        </div>
        <div ref="inputRegion" class="agent-input-region">
          <button
            v-if="!welcome && !scroll.following.value"
            class="agent-jump-bottom"
            @click="scroll.bottom"
          >
            <ArrowDown :size="14" />回到最新消息
          </button>
          <p v-if="notice" class="video-notice agent-notice" role="status">{{ notice }}</p>
          <p v-if="notice && !stoppable" class="agent-recovery-actions">
            <button type="button" @click="refreshChat()">核对已保存状态</button
            ><button
              v-if="canRetry"
              type="button"
              :disabled="!!input.trim()"
              @click="chat.retryMessage()"
            >
              重新发送
            </button>
          </p>
          <form class="agent-composer" @submit.prevent="submitWithContext()">
            <span v-if="context && welcome" class="agent-context-chip"
              ><RouterLink :to="context.path">{{ context.type }} · {{ context.label }}</RouterLink
              ><button type="button" aria-label="移除上下文" @click="removeContext">
                <X :size="13" /></button
            ></span>
            <label class="sr-only" for="agent-message">运维问题</label
            ><textarea
              id="agent-message"
              ref="composer"
              v-model="input"
              :disabled="!canUse || blocked"
              maxlength="12000"
              rows="2"
              :placeholder="welcome ? '描述你要核查的问题…' : '继续追问，或补充现场情况…'"
              @keydown="submitKey"
            />
            <div class="agent-composer-actions">
              <span :class="{ 'agent-key-hint': !stoppable && !reconciling && !panelDirty }">{{
                stoppable
                  ? canStop
                    ? '查询中，可随时请求停止'
                    : stopping
                      ? '等待停止回执'
                      : '正在核对请求'
                  : reconciling
                    ? '正在核对已保存状态'
                    : panelDirty
                      ? '请先完成草稿审阅'
                      : 'Ctrl / ⌘ + Enter 发送'
              }}</span><button
                v-if="stoppable"
                type="button"
                class="agent-stop-button"
                aria-label="停止查询"
                :disabled="!canStop"
                @click="chat.stop()"
              >
                <Square :size="13" fill="currentColor" />{{ stopping ? '停止中' : '停止' }}</button
              ><button
                v-else
                class="primary agent-send-button"
                aria-label="发送消息"
                title="发送消息"
                :disabled="!canUse || blocked || panelBusy || panelDirty || !input.trim()"
              >
                <ArrowUp :size="19" />
              </button>
            </div>
          </form>
          <div v-if="welcome" class="agent-examples">
            <button
              v-for="example in examples"
              :key="example.title"
              :disabled="!canUse || blocked"
              @click="chooseExample(example.text)"
            >
              <component :is="example.icon" :size="15" />{{ example.title }}
            </button>
          </div>
        </div>
      </section>
      <aside
        v-if="panelRunId"
        class="agent-result-panel"
        aria-label="查询结果详情"
        @keydown.esc.prevent.stop="closePanel()"
      >
        <header class="agent-result-header">
          <div role="group" aria-label="结果类型">
            <button
              v-if="selectedRun?.draftId"
              :class="{ active: panelTab === 'draft' }"
              :disabled="panelBusy"
              @click="showDraftTab"
            >
              工单草稿</button
            ><button
              :class="{ active: panelTab === 'evidence' }"
              :disabled="panelBusy"
              @click="panelTab = 'evidence'"
            >
              来源证据
            </button>
          </div>
          <button
            ref="panelClose"
            class="agent-icon-button"
            aria-label="收起结果侧栏"
            :disabled="panelBusy"
            @click="closePanel()"
          >
            <PanelRight :size="17" />
          </button>
        </header>
        <div class="agent-result-content">
          <template v-if="selectedRun"
            ><AgentDraftCard
              v-if="draftVisited && selectedRun.draftId"
              v-show="panelTab === 'draft'"
              :key="authEpoch + ':' + selectedRun.draftId"
              :draft-id="selectedRun.draftId"
              compact
              @busy-change="panelBusy = $event"
              @dirty-change="panelDirty = $event"
              @updated="(draft) => draftUpdated(draft.runId, draft)" /><AgentEvidence
              v-if="panelTab === 'evidence'"
              :key="selectedRun.runId"
              :run="selectedRun"
              :selected-id="evidenceId"
          /></template>
          <p v-else class="agent-side-empty" role="status">
            正在按当前权限核查结果，原内容已隐藏。
          </p>
        </div>
      </aside>
    </div>
  </div>
</template>
