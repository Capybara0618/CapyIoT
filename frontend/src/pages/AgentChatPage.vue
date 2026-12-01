<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import PageHeader from '../components/PageHeader.vue'
import ReadState from '../components/ReadState.vue'
import AgentAnswer from '../components/AgentAnswer.vue'
import AgentDraftCard from '../components/AgentDraftCard.vue'
import { activeRun, runStatus } from '../agentChat'
import { useAgentChat } from '../useAgentChat'
import type { AgentDraft } from '../agentDrafts'
import '../agentChat.css'
import { useRoute } from 'vue-router'
import { core, type Device, type Incident, type Order, type Issue } from '../video'
import { requireIdentity } from '../authorization'

const route = useRoute()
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
        const d = await core<Issue>('/issues/' + encodeURIComponent(issueKey))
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

const historyOpen = ref(false)
const chat = useAgentChat()
const {
  id,
  list,
  total,
  messages,
  runs,
  input,
  error,
  notice,
  loading,
  loadingOlder,
  sending,
  progress,
  phase,
  hasOlder,
  authEpoch,
  canUse,
  canRetry,
  blocked,
  turns,
} = chat
const transcript = ref<HTMLElement | null>(null)
const loadingBacklog = ref(false)
const title = computed(
  () => list.value.find((item) => item.conversationId === id.value)?.title ?? '新的运维对话',
)
const stoppable = computed(
  () => sending.value || Object.values(runs.value).some((run) => activeRun(run.status)),
)
const examples = [
  '查看当前视频设备的连接状态',
  '分析多台摄像机离线的关联线索',
  '查找尚未完成的维修工单',
]
watch(
  () => [messages.value.length, sending.value],
  async () => {
    if (loadingBacklog.value) return
    await nextTick()
    if (transcript.value && !loadingOlder.value)
      transcript.value.scrollTop = transcript.value.scrollHeight
  },
)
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
function submitKey(event: KeyboardEvent) {
  if (event.ctrlKey && event.key === 'Enter' && !event.isComposing) {
    event.preventDefault()
    void submitWithContext()
  }
}
async function submitWithContext() {
  if (!input.value.trim()) return
  // Recheck the pinned object under current authority before every explicit send.
  if (context.value) {
    try {
      await requireIdentity()
      const c = context.value
      await core(
        c.type === '设备'
          ? '/devices/' + c.id
          : c.type === '维修工单'
            ? '/workorders/' + c.id
            : c.type === '异常'
              ? '/issues/' + encodeURIComponent(c.id)
              : '/incidents/' + c.id,
      )
    } catch {
      context.value = null
      error.value = '原业务上下文已不可见，请重新核查后发送'
      return
    }
  }
  const scope = context.value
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
  await chat.submit(content)
}
</script>

<template>
  <div class="video-page agent-page">
    <PageHeader
      ><button :disabled="sending || loading || !id" @click="chat.reload()">
        刷新对话
      </button></PageHeader
    >
    <p v-if="error" class="video-error" role="alert">{{ error }}</p>
    <div class="agent-chat-layout">
      <aside class="agent-sessions" :class="{ expanded: historyOpen }" aria-label="运维对话历史">
        <button
          class="agent-history-toggle"
          :aria-expanded="historyOpen"
          @click="historyOpen = !historyOpen"
        >
          {{ historyOpen ? '收起历史对话' : '查看历史对话' }}
        </button>
        <div class="agent-history-content">
          <RouterLink class="agent-new-session" to="/assistant" @click="historyOpen = false"
            >新建对话</RouterLink
          >
          <h2>最近对话</h2>
          <nav class="agent-session-list" aria-label="会话列表">
            <RouterLink
              v-for="item in list"
              :key="item.conversationId"
              :to="'/assistant/' + encodeURIComponent(item.conversationId)"
              :class="{ selected: item.conversationId === id }"
              @click="historyOpen = false"
              ><strong>{{ item.title }}</strong></RouterLink
            >
          </nav>
          <button
            v-if="list.length < total"
            @click="chat.loadList(true).catch((e) => (error = e.message))"
          >
            加载更多对话
          </button>
        </div>
      </aside>
      <section class="agent-conversation" aria-label="AI运维对话">
        <header class="agent-conversation-title">
          <h2>{{ title }}</h2>
        </header>
        <div v-if="context" class="video-notice">
          <RouterLink :to="context.path">当前{{ context.type }}：{{ context.label }}</RouterLink>
          <button
            type="button"
            class="link"
            @click="
              () => {
                context = null
                contextGeneration++
              }
            "
          >
            移除上下文
          </button>
        </div>
        <div ref="transcript" class="agent-transcript" role="log" aria-label="对话记录">
          <div v-if="!turns.length && !loading" class="agent-welcome">
            <h2>从一个运维问题开始</h2>
            <p>查询设备、核查故障或准备维修工单。</p>
            <div class="agent-examples">
              <button
                v-for="example in examples"
                :key="example"
                :disabled="!canUse || blocked"
                @click="input = example"
              >
                {{ example }}
              </button>
            </div>
          </div>
          <button
            v-if="hasOlder"
            :disabled="loadingOlder"
            class="agent-load-older"
            @click="loadOlder"
          >
            {{ loadingOlder ? '正在读取…' : '查看更早消息' }}
          </button>
          <ReadState v-if="loading" status="loading" />
          <article v-for="turn in turns" :key="turn.message.messageId" class="agent-turn">
            <div v-if="turn.message.role === 'USER'" class="agent-user-message">
              <p>{{ turn.message.content }}</p>
            </div>
            <div v-if="turn.run" class="agent-assistant-message" :data-run-id="turn.run.runId">
              <div class="agent-answer-heading">
                <strong>运维助手</strong><span>{{ runStatus(turn.run.status) }}</span>
              </div>
              <AgentAnswer :run="turn.run" />
              <p v-if="['FAILED', 'TIMED_OUT'].includes(turn.run.status)" class="video-notice">
                本次查询未完成，不能据此判断设备正常或没有异常。你可以调整问题后重新查询。
              </p>
              <p v-if="turn.run.status === 'CANCELLED'" class="video-muted">
                查询已停止。已保存的证据和草稿仍可按当前权限核查。
              </p>
              <AgentDraftCard
                v-if="turn.run.draftId && turn.run.contentStatus === 'VISIBLE'"
                :key="authEpoch + ':' + turn.run.draftId"
                :draft-id="turn.run.draftId"
                @updated="(draft) => draftUpdated(turn.run!.runId, draft)"
              />
            </div>
          </article>
          <div v-if="sending" class="agent-progress" role="status" aria-live="polite">
            <p>{{ phase }}</p>
            <ul v-if="progress.length">
              <li v-for="step in progress" :key="step.callId">
                <span>{{ step.label }}</span><small>{{
                  step.status === 'STARTED'
                    ? '进行中'
                    : ['SUCCEEDED', 'EMPTY'].includes(step.status)
                      ? '已完成'
                      : '未完成'
                }}</small>
              </li>
            </ul>
          </div>
        </div>
        <form class="agent-composer" @submit.prevent="submitWithContext()">
          <p v-if="notice" class="video-notice" role="status">{{ notice }}</p>
          <label for="agent-message">运维问题</label
          ><textarea
            id="agent-message"
            v-model="input"
            :disabled="!canUse || blocked"
            maxlength="12000"
            rows="3"
            placeholder="描述设备、区域和需要核查的问题…"
            @keydown="submitKey"
          />
          <div class="agent-composer-actions">
            <small>{{ input.length }}/12000 · Ctrl + Enter 发送 · 发送后才调用模型</small
            ><button v-if="stoppable" type="button" @click="chat.stop()">停止查询</button
            ><button v-else class="primary" :disabled="!canUse || blocked || !input.trim()">
              发送消息
            </button>
          </div>
          <p v-if="sending" class="video-muted">
            切换会话或离开页面会停止当前查询，已保存结果会保留。
          </p>
          <p v-if="notice && !stoppable" class="agent-recovery-actions">
            <button type="button" @click="chat.reload()">核对已保存状态</button
            ><button v-if="canRetry" type="button" @click="chat.retryMessage()">
              按原请求重试消息
            </button>
          </p>
        </form>
      </section>
    </div>
  </div>
</template>
