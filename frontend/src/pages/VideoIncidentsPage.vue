<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import PageHeader from '../components/PageHeader.vue'
import ReadState from '../components/ReadState.vue'
import DetailDrawer from '../components/DetailDrawer.vue'
import DevicePicker from '../components/DevicePicker.vue'
import IncidentClosurePanel from '../components/IncidentClosurePanel.vue'
import IncidentDetailContent from '../components/IncidentDetailContent.vue'
import DeviceReference from '../components/DeviceReference.vue'
import IncidentEvidenceGroups from '../components/IncidentEvidenceGroups.vue'
import ValueBadge from '../components/ValueBadge.vue'
import {
  allowed,
  command,
  core,
  label,
  loadMe,
  query,
  type Anomaly,
  type Incident,
  type Page,
} from '../video'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
import { usePageQuery } from '../composables/usePageQuery'
import { formatTime } from '../domain'
import { redactedPayload } from '../presentation'
const route = useRoute(),
  url = usePageQuery(),
  view = ref(route.query.view === 'anomalies' ? 'anomalies' : 'incidents'),
  page = ref(url.page.value),
  anomalyPage = ref(Math.max(1, Number(route.query.anomalyPage) || 1))
const canAgent = allowed('agent.use'),
  canReview = allowed('incident.review'),
  canPriority = allowed('incident.priority.change'),
  canDismiss = allowed('anomaly.dismiss'),
  canCreate = allowed('workorder.create'),
  canClose = allowed('incident.close')
const filters = reactive({
  status: String(route.query.status ?? ''),
  priority: String(route.query.priority ?? ''),
  areaId: String(route.query.areaId ?? ''),
  deviceId: String(route.query.deviceId ?? ''),
  from: String(route.query.from ?? ''),
  to: String(route.query.to ?? ''),
})
const areaOptions = ref<{ areaId: string; name: string }[]>([])
const anomalyType = ref(String(route.query.anomalyType ?? '')),
  severity = ref(String(route.query.severity ?? ''))
const anomalyStatus = ref(String(route.query.anomalyStatus ?? 'ACTIVE')),
  selected = ref<Incident | null>(null),
  anomaly = ref<Anomaly | null>(null),
  checked = ref<string[]>([]),
  error = ref(''),
  busy = ref(false),
  action = ref('')
const form = reactive({
  reason: '',
  priority: 'P3',
  title: '',
  text: '',
  evidenceIds: [] as string[],
})
const incidents = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Incident>>(
      '/incidents?' +
        query({
          ...filters,
          from: filters.from ? new Date(filters.from).toISOString() : undefined,
          to: filters.to ? new Date(filters.to).toISOString() : undefined,
          page: page.value,
          size: 20,
        }),
      { signal },
    ),
  (r) => !r.items.length,
)
const anomalies = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Anomaly>>(
      '/anomalies?' +
        query({
          status: anomalyStatus.value,
          anomalyType: anomalyType.value,
          severity: severity.value,
          from: filters.from ? new Date(filters.from).toISOString() : undefined,
          to: filters.to ? new Date(filters.to).toISOString() : undefined,
          deviceId: filters.deviceId,
          page: anomalyPage.value,
          size: 20,
        }),
      { signal },
    ),
  (r) => !r.items.length,
)
function evidencePayload(value: unknown) {
  if (typeof value === 'string') {
    try {
      return redactedPayload(JSON.parse(value))
    } catch {
      return '原始内容无法解析'
    }
  }
  return redactedPayload(value)
}
function evidenceText(value: unknown) {
  const payload = evidencePayload(value)
  if (payload && typeof payload === 'object' && 'anomalyType' in payload)
    return label(String(payload.anomalyType)) + ' · 设备观测记录'
  return '设备观测记录，请结合当前状态核查'
}
async function run(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await task()
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    busy.value = false
  }
}
async function reloadAnomalies(next = anomalyPage.value) {
  anomalyPage.value = next
  await url.update({
    ...filters,
    view: 'anomalies',
    anomalyType: anomalyType.value,
    severity: severity.value,
    anomalyStatus: anomalyStatus.value,
    anomalyPage: next,
  })
  await anomalies.refresh()
}
async function changeView(value: string) {
  view.value = value
  await url.update({ view: value })
}
async function reload(next = page.value) {
  page.value = next
  await url.update({ ...filters, page: next })
  await incidents.refresh()
}
const closureDirty = ref(false),
  closureBusy = ref(false)
const moreMenu = ref<HTMLDetailsElement | null>(null),
  actionForm = ref<HTMLFormElement | null>(null)
const incidentDirty = computed(
  () =>
    closureDirty.value ||
    (['confirm', 'reject', 'priority', 'cause'].includes(action.value) &&
      (!!form.reason ||
        !!form.text ||
        !!form.evidenceIds.length ||
        (action.value === 'priority' && form.priority !== selected.value?.priority))),
)
function inspectAnomaly(id: string) {
  void run(async () => {
    anomaly.value = await core<Anomaly>('/anomalies/' + encodeURIComponent(id))
  })
}
const openingId = ref<string | null>(null)
let opening = 0
async function open(id: string) {
  const current = ++opening
  openingId.value = id
  try {
    const result = await core<Incident>('/incidents/' + encodeURIComponent(id))
    if (current !== opening) return
    selected.value = result
    action.value = ''
    closureDirty.value = false
    closureBusy.value = false
    await url.update({ id })
  } finally {
    if (current === opening) openingId.value = null
  }
}
function close() {
  openingId.value = null
  ++opening
  selected.value = null
  action.value = ''
  closureDirty.value = false
  closureBusy.value = false
  void url.update({ id: null })
}
function closeAnomaly() {
  anomaly.value = null
  if (action.value === 'dismiss') action.value = ''
}
function chooseAction(value: string) {
  moreMenu.value?.removeAttribute('open')
  action.value = value
  closureDirty.value = false
  closureBusy.value = false
  form.reason = ''
  form.text = ''
  form.evidenceIds = []
  form.priority = selected.value?.priority ?? 'P3'
  void nextTick(() => {
    actionForm.value?.scrollIntoView({ block: 'nearest' })
    actionForm.value
      ?.querySelector<HTMLElement>('textarea,select,input')
      ?.focus({ preventScroll: true })
  })
}
async function submit() {
  await run(async () => {
    if (action.value === 'group') {
      const result = await command<{ incidentId: string }>('/incidents', {
        title: form.title,
        reason: form.reason,
        priority: form.priority,
        anomalyIds: checked.value,
      })
      checked.value = []
      await open(result.incidentId)
    } else if (action.value === 'dismiss' && anomaly.value) {
      await command('/anomalies/' + anomaly.value.anomalyId + '/dismiss', {
        reason: form.reason,
        expectedVersion: anomaly.value.version,
      })
      anomaly.value = null
    } else if (selected.value) {
      const d = selected.value
      const body = { reason: form.reason, expectedVersion: d.version }
      const a = action.value
      await command(
        '/incidents/' +
          d.incidentId +
          '/' +
          (a === 'confirm' || a === 'reject' ? 'review' : a === 'cause' ? 'root-cause' : a),
        {
          ...body,
          ...(a === 'confirm' || a === 'reject'
            ? { decision: a === 'confirm' ? 'CONFIRM' : 'REJECT' }
            : a === 'priority'
              ? { priority: form.priority }
              : a === 'cause'
                ? {
                    rootCauseStatus: 'CONFIRMED',
                    confirmedRootCauseText: form.text,
                    evidenceReferenceIds: form.evidenceIds,
                  }
                : {}),
        },
        ['priority', 'cause'].includes(a) ? 'PATCH' : 'POST',
      )
      await open(d.incidentId)
    }
    action.value = ''
    await Promise.allSettled([incidents.refresh(), anomalies.refresh()])
  })
}
onMounted(
  () =>
    void run(async () => {
      await loadMe()
      void core<{ areaId: string; name: string }[]>('/areas')
        .then((r) => {
          areaOptions.value = r
        })
        .catch(() => {})
      await Promise.allSettled([incidents.refresh(), anomalies.refresh()])
      if (route.query.id) await open(String(route.query.id))
    }),
)
</script>
<template>
  <div class="video-page">
    <PageHeader
      ><button
        @click="
          () => {
            incidents.refresh()
            anomalies.refresh()
          }
        "
      >
        刷新
      </button></PageHeader
    >
    <p v-if="error" class="video-error" role="alert">{{ error }}</p>
    <div class="video-actions video-tabs">
      <button :class="{ primary: view === 'incidents' }" @click="changeView('incidents')">
        故障待办</button
      ><button :class="{ primary: view === 'anomalies' }" @click="changeView('anomalies')">
        活动异常
      </button>
    </div>
    <section v-if="view === 'incidents'" class="video-panel">
      <form class="video-toolbar incident-filters" @submit.prevent="reload(1)">
        <select v-model="filters.status" aria-label="故障状态">
          <option value="">全部状态</option>
          <option
            v-for="s in [
              'PENDING_REVIEW',
              'OPEN',
              'PROCESSING',
              'PENDING_CLOSE',
              'CLOSED',
              'REJECTED',
            ]"
            :key="s"
            :value="s"
          >
            {{ label(s) }}
          </option></select
        ><select v-model="filters.priority" aria-label="优先级">
          <option value="">全部优先级</option>
          <option v-for="p in ['P1', 'P2', 'P3', 'P4']" :key="p">{{ p }}</option></select
        ><select v-model="filters.areaId" aria-label="区域">
          <option value="">全部可见区域</option>
          <option v-for="a in areaOptions" :key="a.areaId" :value="a.areaId">
            {{ a.name }}
          </option></select
        ><button>查询</button>
        <details
          class="advanced-filters"
          :open="!!(filters.from || filters.to || filters.deviceId)"
        >
          <summary>时间与设备筛选</summary>
          <div class="advanced-filter-body">
            <label
              >发现起始<input
                v-model="filters.from"
                aria-label="发现起始"
                type="datetime-local" /></label
            ><label
              >发现截止<input
                v-model="filters.to"
                aria-label="发现截止"
                type="datetime-local" /></label
            ><DevicePicker v-model="filters.deviceId" label="关联设备" :active-only="false" />
          </div>
        </details>
      </form>
      <ReadState
        :status="incidents.status.value"
        :error="incidents.error.value"
        @retry="incidents.refresh()"
      />
      <div
        v-show="!incidents.loading.value || !!incidents.data.value"
        class="video-table-wrap data-reveal"
      >
        <table class="video-table responsive-records">
          <thead>
            <tr>
              <th>故障</th>
              <th>优先级</th>
              <th>状态</th>
              <th>根因</th>
              <th>首次发现</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="i in incidents.data.value?.items" :key="i.incidentId">
              <td class="record-identity">
                <strong class="table-title">{{ i.title }}</strong><small>{{ i.incidentNo }}</small>
              </td>
              <td data-label="优先级">
                <span class="priority" :class="{ urgent: i.priority === 'P1' }">{{
                  i.priority
                }}</span>
              </td>
              <td data-label="状态"><ValueBadge :value="i.status" /></td>
              <td data-label="根因">{{ label(i.rootCauseStatus) }}</td>
              <td data-label="首次发现">{{ formatTime(i.openedAt) }}</td>
              <td class="record-actions">
                <button
                  class="link"
                  :aria-busy="openingId === i.incidentId"
                  @click="open(i.incidentId).catch((e) => (error = e.message))"
                >
                  <span
                    v-if="openingId === i.incidentId"
                    class="action-pending"
                    aria-hidden="true"
                  ></span
                  >详情与研判
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="video-pager">
        <span>共 {{ incidents.data.value?.total ?? '—' }} 项 · 第 {{ page }} 页</span
        ><button :disabled="page <= 1" @click="reload(page - 1)">上一页</button
        ><button
          :disabled="!incidents.data.value || page * 20 >= incidents.data.value.total"
          @click="reload(page + 1)"
        >
          下一页
        </button>
      </div>
    </section>
    <section v-else class="video-panel">
      <h2>设备活动异常</h2>
      <div class="video-toolbar">
        <select v-model="anomalyStatus" aria-label="异常状态" @change="reloadAnomalies(1)">
          <option v-for="s in ['ACTIVE', 'RECOVERED', 'DISMISSED']" :key="s" :value="s">
            {{ label(s) }}
          </option></select
        ><select v-model="anomalyType" aria-label="异常类型">
          <option value="">全部类型</option>
          <option
            v-for="t in [
              'DEVICE_CONNECTION_LOST',
              'CAMERA_NO_VIDEO',
              'NVR_RECORDING_STOPPED',
              'SWITCH_PORT_LINK_DOWN',
              'SWITCH_POE_FAULT',
            ]"
            :key="t"
            :value="t"
          >
            {{ label(t) }}
          </option></select
        ><select v-model="severity" aria-label="异常严重程度">
          <option value="">全部严重程度</option>
          <option v-for="s in ['WARNING', 'FAULT']" :key="s" :value="s">
            {{ label(s) }}
          </option></select
        ><DevicePicker v-model="filters.deviceId" label="异常关联设备" :active-only="false" /><input
          v-model="filters.from"
          aria-label="异常起始"
          type="datetime-local"
        /><input v-model="filters.to" aria-label="异常截止" type="datetime-local" /><button
          @click="reloadAnomalies(1)"
        >
          查询异常</button
        ><button v-if="canReview" :disabled="!checked.length" @click="chooseAction('group')">
          将选中异常归组为故障
        </button>
      </div>
      <ReadState
        :status="anomalies.status.value"
        :error="anomalies.error.value"
        @retry="anomalies.refresh()"
      />
      <table class="video-table">
        <thead>
          <tr>
            <th>选择</th>
            <th>设备与异常</th>
            <th>状态</th>
            <th>观测</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="a in anomalies.data.value?.items" :key="a.anomalyId">
            <td>
              <input
                v-if="a.status === 'ACTIVE'"
                v-model="checked"
                type="checkbox"
                :value="a.anomalyId"
                :aria-label="'选择异常 ' + a.anomalyId"
              />
            </td>
            <td>
              {{ label(a.anomalyType) }}<small>{{ a.deviceId }}</small>
            </td>
            <td><ValueBadge :value="a.status" /></td>
            <td>{{ formatTime(a.lastObservedAt) }}</td>
            <td>
              <button
                @click="
                  run(async () => {
                    anomaly = await core<Anomaly>('/anomalies/' + a.anomalyId)
                  })
                "
              >
                查看证据
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <div class="video-pager">
        <span>共 {{ anomalies.data.value?.total ?? '—' }} 项</span
        ><button :disabled="anomalyPage <= 1" @click="reloadAnomalies(anomalyPage - 1)">
          上一页异常</button
        ><button
          :disabled="!anomalies.data.value || anomalyPage * 20 >= anomalies.data.value.total"
          @click="reloadAnomalies(anomalyPage + 1)"
        >
          下一页异常
        </button>
      </div>
    </section>
    <DetailDrawer
      v-if="selected"
      :title="selected.title"
      :dirty="incidentDirty"
      :busy="busy || closureBusy"
      @close="close"
    >
      <p v-if="error" class="video-error" role="alert">{{ error }}</p>
      <IncidentDetailContent
        :key="selected.incidentId"
        :incident="selected"
        :editing="['confirm', 'reject', 'priority', 'cause', 'closure'].includes(action)"
        @inspect="inspectAnomaly"
      >
        <template #actions>
          <div v-if="!action" class="incident-actions">
            <button
              v-if="canReview && selected.status === 'PENDING_REVIEW'"
              class="primary"
              @click="chooseAction('confirm')"
            >
              确认需要处置
            </button>
            <RouterLink
              v-if="canCreate && ['OPEN', 'PROCESSING'].includes(selected.status)"
              class="incident-primary-link"
              :to="'/workorders?incidentId=' + selected.incidentId"
              >创建维修工单</RouterLink
            >
            <button
              v-if="canClose && ['OPEN', 'PROCESSING', 'PENDING_CLOSE'].includes(selected.status)"
              :class="{ primary: selected.status === 'PENDING_CLOSE' }"
              @click="chooseAction('closure')"
            >
              核查并关闭故障
            </button>
            <RouterLink v-if="canAgent" :to="'/assistant?incidentId=' + selected.incidentId"
              >AI辅助分析</RouterLink
            >
            <details
              v-if="(canReview || canPriority) && !['CLOSED', 'REJECTED'].includes(selected.status)"
              ref="moreMenu"
              class="incident-more"
            >
              <summary>更多操作</summary>
              <div class="incident-more-menu">
                <button
                  v-if="canReview && selected.status === 'PENDING_REVIEW'"
                  @click="chooseAction('reject')"
                >
                  拒绝关联</button
                ><button v-if="canPriority" @click="chooseAction('priority')">调整优先级</button
                ><button v-if="canReview" @click="chooseAction('cause')">确认根因</button>
              </div>
            </details>
          </div>
        </template>
        <template #form>
          <form
            v-if="['confirm', 'reject', 'priority', 'cause'].includes(action)"
            ref="actionForm"
            class="video-form"
            @submit.prevent="submit"
          >
            <h3>
              核对并提交{{
                action === 'cause'
                  ? '根因确认'
                  : action === 'priority'
                    ? '优先级变更'
                    : action === 'confirm'
                      ? '处置研判'
                      : '拒绝关联'
              }}
            </h3>
            <p v-if="action === 'confirm'" class="incident-action-note">
              确认需要处置不代表已确认根因。
            </p>
            <label v-if="action === 'priority'"
              >优先级<select v-model="form.priority">
                <option v-for="p in ['P1', 'P2', 'P3', 'P4']" :key="p">{{ p }}</option>
              </select></label
            ><template v-if="action === 'cause'"
              ><label
                >确认结论<textarea v-model="form.text" required maxlength="2000"></textarea></label
              ><label
                >支持证据<select v-model="form.evidenceIds" multiple required>
                  <option
                    v-for="(e, index) in selected.evidenceReferences"
                    :key="e.evidenceId"
                    :value="e.evidenceId"
                  >
                    {{ index + 1 }} · {{ evidenceText(e.summaryJson) }} ·
                    {{ formatTime(e.receivedAt) }}
                  </option>
                </select></label
              ></template
            ><label
              >依据与原因<textarea
                v-model="form.reason"
                required
                maxlength="1000"
              ></textarea></label
            ><button class="primary" :disabled="busy">确认提交</button
            ><button type="button" @click="action = ''">取消操作</button>
          </form>
          <IncidentClosurePanel
            v-if="action === 'closure'"
            :incident-id="selected.incidentId"
            @dirty-change="closureDirty = $event"
            @busy-change="closureBusy = $event"
            @closed="
              run(async () => {
                await open(selected!.incidentId)
                await incidents.refresh()
              })
            "
          />
        </template>
      </IncidentDetailContent>
    </DetailDrawer>
    <DetailDrawer
      v-if="anomaly"
      title="异常证据核查"
      :dirty="action === 'dismiss' && !!form.reason"
      :busy="busy"
      @close="closeAnomaly"
    >
      <div class="incident-status">
        <strong>{{ label(anomaly.anomalyType) }}</strong><ValueBadge :value="anomaly.status" />
      </div>
      <p><DeviceReference :device-id="anomaly.deviceId" /></p>
      <IncidentEvidenceGroups
        :evidence="anomaly.evidenceReferences ?? []"
        :links="[{ anomalyId: anomaly.anomalyId, deviceId: anomaly.deviceId }]"
      />
      <button v-if="canDismiss && anomaly.status === 'ACTIVE'" @click="chooseAction('dismiss')">
        排除异常
      </button>
      <form v-if="action === 'dismiss'" class="video-form" @submit.prevent="submit">
        <p class="video-notice">排除不表示设备已经恢复，请提供依据。</p>
        <label>依据<textarea v-model="form.reason" required maxlength="1000"></textarea></label>
        <p v-if="error" role="alert">{{ error }}</p>
        <button :disabled="busy">确认排除</button>
      </form></DetailDrawer
    >
    <DetailDrawer
      v-if="action === 'group'"
      title="将活动异常归为故障"
      :dirty="!!form.title || !!form.reason"
      :busy="busy"
      @close="action = ''"
      ><p>已选 {{ checked.length }} 条活动异常。请核对关联依据。</p>
      <form class="video-form" @submit.prevent="submit">
        <label>标题<input v-model="form.title" required maxlength="160" /></label
        ><label
          >优先级<select v-model="form.priority">
            <option v-for="p in ['P1', 'P2', 'P3', 'P4']" :key="p">{{ p }}</option>
          </select></label
        ><label
          >归组依据<textarea v-model="form.reason" required maxlength="1000"></textarea>
        </label>
        <p v-if="error" role="alert">{{ error }}</p>
        <button :disabled="busy">确认归组</button>
      </form></DetailDrawer
    >
  </div>
</template>
