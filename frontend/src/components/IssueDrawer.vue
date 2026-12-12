<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DetailDrawer from './DetailDrawer.vue'
import ReadState from './ReadState.vue'
import IncidentEvidenceGroups from './IncidentEvidenceGroups.vue'
import IncidentClosurePanel from './IncidentClosurePanel.vue'
import IncidentCorrelation from './IncidentCorrelation.vue'
import IssueDiagnosis from './IssueDiagnosis.vue'
import {
  allowed,
  command,
  core,
  issuePath,
  issueConditions,
  issueStages,
  label,
  type Issue,
} from '../video'
import { formatTime } from '../domain'
const props = defineProps<{ issueKey: string }>()
const actionNames: Record<string, string> = {
  'no-dispatch': '确认无需派修',
  reopen: '重新处理',
  reject: '拒绝本次关联',
  priority: '调整优先级',
  cause: '确认根因',
  dismiss: '标记为误报',
}
const historyNames: Record<string, string> = {
  IssueNoDispatch: '无需派修',
  IssueReopened: '重新处理',
  IncidentReviewed: '关联研判',
  IncidentCreated: '建立处理记录',
  IncidentClosed: '确认结束',
}
const emit = defineEmits<{ close: []; changed: [key: string] }>()
const value = ref<Issue | null>(null),
  loading = ref(false),
  error = ref(''),
  busy = ref(false),
  action = ref(''),
  reason = ref(''),
  text = ref(''),
  priority = ref('P2'),
  acknowledge = ref(false),
  closureDirty = ref(false),
  closureBusy = ref(false)
const selectedEvidence = ref<string[]>([])
const eligibleEvidence = computed(() => {
  const detail = value.value?.detail
  const active = new Set(
    detail?.anomalyLinks?.filter((link) => !link.unlinkedAt).map((link) => link.anomalyId),
  )
  return (
    detail?.evidenceReferences?.filter((row) => row.anomalyId && active.has(row.anomalyId)) ?? []
  )
})
const canConfirmCause = computed(() => {
  const ids = new Set(eligibleEvidence.value.map((row) => row.evidenceId))
  return (
    selectedEvidence.value.length > 0 &&
    selectedEvidence.value.length <= 100 &&
    selectedEvidence.value.every((id) => ids.has(id)) &&
    !!text.value.trim() &&
    !!reason.value.trim()
  )
})
const dirty = computed(
  () =>
    selectedEvidence.value.length > 0 ||
    !!reason.value ||
    !!text.value ||
    acknowledge.value ||
    (action.value === 'priority' && priority.value !== value.value?.priority) ||
    closureDirty.value,
)
const terminal = computed(() => value.value?.stage === 'ENDED')
const incident = computed(() => value.value?.sourceType === 'incident')
const canReview = allowed('incident.review'),
  canCreate = allowed('workorder.create'),
  canClose = allowed('incident.close'),
  canPriority = allowed('incident.priority.change'),
  canDismiss = allowed('anomaly.dismiss'),
  canAgent = allowed('agent.use')
function handleClosed() {
  choose('')
  if (value.value) emit('changed', value.value.issueKey)
  void load()
}
let generation = 0
async function load() {
  const current = ++generation
  loading.value = true
  error.value = ''
  try {
    const result = await core<Issue>(issuePath(props.issueKey))
    if (current === generation) value.value = result
  } catch (e) {
    if (current === generation) error.value = (e as Error).message
  } finally {
    if (current === generation) loading.value = false
  }
}
function choose(next: string) {
  action.value = next
  selectedEvidence.value = []
  reason.value = ''
  text.value = ''
  acknowledge.value = false
  priority.value = value.value?.priority ?? 'P2'
}
async function submit() {
  const issue = value.value
  if (!issue || busy.value || (action.value === 'cause' && !canConfirmCause.value)) return
  busy.value = true
  error.value = ''
  try {
    let path = issuePath(issue.issueKey) + '/' + action.value
    let body: Record<string, unknown> = { reason: reason.value, expectedVersion: issue.version }
    let method = 'POST'
    if (action.value === 'no-dispatch') body.acknowledgeActive = acknowledge.value
    else if (action.value === 'reject') {
      path = '/incidents/' + issue.sourceId + '/review'
      body.decision = 'REJECT'
    } else if (action.value === 'priority') {
      path = '/incidents/' + issue.sourceId + '/priority'
      body.priority = priority.value
      method = 'PATCH'
    } else if (action.value === 'cause') {
      path = '/incidents/' + issue.sourceId + '/root-cause'
      body = {
        ...body,
        rootCauseStatus: 'CONFIRMED',
        confirmedRootCauseText: text.value,
        evidenceReferenceIds: [...selectedEvidence.value],
      }
      method = 'PATCH'
    } else if (action.value === 'dismiss') {
      path = '/anomalies/' + issue.sourceId + '/dismiss'
      body.expectedVersion = issue.detail?.version
    }
    const result = await command<{ issueKey?: string }>(path, body, method)
    choose('')
    emit('changed', result.issueKey ?? issue.issueKey)
    if (!result.issueKey || result.issueKey === props.issueKey) await load()
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    busy.value = false
  }
}
watch(
  () => props.issueKey,
  () => {
    value.value = null
    choose('')
    void load()
  },
  { immediate: true },
)
</script>
<template>
  <DetailDrawer
    :title="value?.title ?? '异常详情'"
    :dirty="dirty"
    :busy="busy || closureBusy"
    @close="emit('close')"
  >
    <ReadState
      :status="loading ? (value ? 'refreshing' : 'loading') : error ? 'error' : 'ready'"
      :error="error ? new Error(error) : null"
      @retry="load"
    />
    <template v-if="value">
      <div class="issue-status-line">
        <span class="issue-stage" :data-stage="value.stage">{{
          issueStages[value.stage]
        }}</span><strong>{{ value.priority }}</strong
        ><span :class="['issue-condition', value.currentCondition.toLowerCase()]">{{
          issueConditions[value.currentCondition]
        }}</span>
      </div>
      <p class="issue-impact">
        {{ value.affectedCount }} 台设备 ·
        {{ [...new Set(value.devices.map((d) => d.areaPath || '位置待补充'))].join('、') }}
      </p>
      <IssueDiagnosis v-if="!action && !terminal" :key="value.issueKey" :issue="value" />
      <IncidentCorrelation
        v-if="incident && (!action || action === 'cause' || action === 'reject')"
        :issue="value"
      />
      <div v-if="!action" class="video-actions issue-main-actions">
        <RouterLink
          v-if="
            !terminal &&
            canCreate &&
            (canReview || ['OPEN', 'PROCESSING'].includes(value.nativeStatus)) &&
            value.workOrdersAvailability === 'AVAILABLE' &&
            !value.workOrderProgress?.pending
          "
          :to="{ path: '/workorders', query: { issueKey: value.issueKey, create: 'true' } }"
          class="button primary"
          >{{ value.workOrderProgress?.total ? '查看工单并安排维修' : '安排维修' }}</RouterLink
        >
        <button
          v-if="
            !terminal &&
            canReview &&
            value.workOrdersAvailability === 'AVAILABLE' &&
            !value.workOrderProgress?.total &&
            !value.workOrderProgress?.pending
          "
          @click="choose('no-dispatch')"
        >
          无需派修
        </button>
        <button
          v-if="incident && !terminal && canClose && value.nativeStatus !== 'PENDING_REVIEW'"
          @click="choose('close')"
        >
          确认处理结果
        </button>
        <button
          v-if="value.nativeStatus === 'NO_DISPATCH' && canReview"
          class="primary"
          @click="choose('reopen')"
        >
          重新处理
        </button>
        <RouterLink
          v-if="canAgent"
          :to="{ path: '/assistant', query: { issueKey: value.issueKey } }"
          class="button"
          >AI 辅助分析</RouterLink
        >
      </div>
      <form
        v-if="action && action !== 'close'"
        class="video-form issue-action-form"
        @submit.prevent="submit"
      >
        <h3>{{ actionNames[action] }}</h3>
        <label v-if="action === 'priority'"
          >优先级<select v-model="priority">
            <option v-for="p in ['P1', 'P2', 'P3', 'P4']" :key="p">{{ p }}</option>
          </select></label
        >
        <label v-if="action === 'cause'"
          >根因结论<textarea v-model="text" required maxlength="2000" />
        </label>
        <section v-if="action === 'cause'" aria-label="选择根因证据">
          <p v-if="eligibleEvidence.length" class="video-muted" aria-live="polite">
            展开关联异常，勾选支持结论的观测。已选 {{ selectedEvidence.length }} / 100
          </p>
          <p v-else class="video-notice">暂无仍与本次故障关联的观测，暂时无法确认根因。</p>
          <IncidentEvidenceGroups
            v-if="eligibleEvidence.length"
            v-model:selected="selectedEvidence"
            :evidence="eligibleEvidence"
            :links="value.detail?.anomalyLinks"
          />
        </section>
        <label
          >处理说明<textarea
            v-model="reason"
            required
            maxlength="1000"
            placeholder="说明本次决定的依据"
          />
        </label>
        <label v-if="action === 'no-dispatch'" class="issue-ack"
          ><input
            v-model="acknowledge"
            type="checkbox"
          />我已核查；即使设备异常仍在持续，本次也无需安排维修。</label
        >
        <p v-if="action === 'reject'" class="video-notice">只解除本次关联，各设备异常仍保留。</p>
        <div class="video-actions">
          <button type="button" :disabled="busy" @click="choose('')">返回</button
          ><button class="primary" :disabled="busy || (action === 'cause' && !canConfirmCause)">
            {{ busy ? '正在提交' : '确认提交' }}
          </button>
        </div>
      </form>
      <section v-else-if="action === 'close' && incident">
        <button :disabled="closureBusy" @click="choose('')">返回详情</button>
        <IncidentClosurePanel
          :incident-id="value.sourceId"
          @dirty-change="closureDirty = $event"
          @busy-change="closureBusy = $event"
          @closed="handleClosed"
        />
      </section>
      <template v-else>
        <section class="issue-detail-section">
          <h3>影响设备</h3>
          <ul class="issue-device-list">
            <li v-for="d in value.devices" :key="d.deviceId">
              <RouterLink :to="{ path: '/devices', query: { id: d.deviceId } }">{{
                d.name
              }}</RouterLink><span
                >{{ label(d.connectivityStatus) }} · {{ label(d.healthStatus) }}
                <small v-if="d.healthReason" class="health-reason"
                  >{{ d.healthReason
                  }}<template v-if="d.healthObservedAt">
                    · {{ formatTime(d.healthObservedAt) }}</template
                  ></small
                ></span
              >
            </li>
          </ul>
        </section>
        <section v-if="incident" class="issue-detail-section">
          <h3>维修进度</h3>
          <p v-if="value.workOrdersAvailability !== 'AVAILABLE'" class="video-notice">
            维修进度暂时无法核实。<button class="link" @click="load">重新读取</button>
          </p>
          <p v-else-if="value.workOrderProgress?.pending" class="video-notice">
            有派修操作等待核对。<RouterLink to="/workorders">核对原操作</RouterLink>
          </p>
          <ul v-else-if="value.detail?.workOrders?.length" class="issue-device-list">
            <li v-for="order in value.detail.workOrders" :key="order.workOrderId">
              <RouterLink :to="{ path: '/workorders', query: { id: String(order.workOrderId) } }">{{
                order.workOrderNo
              }}</RouterLink><span>{{ label(order.status) }}</span>
            </li>
          </ul>
          <p v-else class="video-muted">{{ terminal ? '本次未创建维修工单' : '尚未安排维修' }}</p>
        </section>
        <details class="issue-detail-section">
          <summary>观测证据 · {{ value.detail?.evidenceReferences?.length ?? 0 }}</summary>
          <IncidentEvidenceGroups
            :evidence="value.detail?.evidenceReferences ?? []"
            :links="value.detail?.anomalyLinks"
          />
        </details>
        <details class="issue-detail-section">
          <summary>处理记录</summary>
          <ul class="issue-history">
            <li v-for="(entry, index) in value.handlingHistory" :key="index">
              <strong>{{ historyNames[entry.type] ?? '更新处理记录' }}</strong>
              <p>{{ entry.reason }}</p>
              <span>{{ entry.by }} · {{ formatTime(entry.at) }}</span>
            </li>
          </ul>
          <p v-if="!value.handlingHistory?.length" class="video-muted">暂无人工处理记录</p>
        </details>
        <details
          v-if="!terminal && (canReview || canPriority || canDismiss)"
          class="issue-detail-section"
        >
          <summary>更多操作</summary>
          <div class="video-actions">
            <button v-if="incident && canPriority" @click="choose('priority')">调整优先级</button
            ><button v-if="incident && canReview" @click="choose('cause')">确认根因</button
            ><button
              v-if="value.nativeStatus === 'PENDING_REVIEW' && canReview"
              @click="choose('reject')"
            >
              拒绝本次关联</button
            ><button v-if="!incident && canDismiss" @click="choose('dismiss')">标记为误报</button>
          </div>
        </details>
        <details class="issue-detail-section issue-technical">
          <summary>技术信息</summary>
          <p>{{ value.sourceId }}</p>
          <p>数据版本 {{ value.version }} · 首次发现 {{ formatTime(value.openedAt) }}</p>
        </details>
      </template>
    </template>
  </DetailDrawer>
</template>
<style scoped>
.health-reason {
  display: block;
  color: var(--text-muted);
  overflow-wrap: anywhere;
}
</style>
