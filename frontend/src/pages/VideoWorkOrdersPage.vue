<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import WorkOrderCreate from '../components/WorkOrderCreate.vue'
import DetailDrawer from '../components/DetailDrawer.vue'
import ReadState from '../components/ReadState.vue'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
import { usePageQuery } from '../composables/usePageQuery'
import PageHeader from '../components/PageHeader.vue'
import ValueBadge from '../components/ValueBadge.vue'
import {
  allowed,
  command,
  uncertainWorkOrder,
  checkWorkOperation,
  retryWorkOrderCommand,
  restoreWorkOperation,
  core,
  label,
  loadMe,
  me,
  query,
  type Order,
  type Page,
} from '../video'
import { formatTime } from '../domain'
import { ClipboardList, Plus, RefreshCw, CircleDot } from 'lucide-vue-next'
const route = useRoute(),
  canCreate = allowed('workorder.create'),
  canAssign = allowed('workorder.assign'),
  canReassign = allowed('workorder.reassign'),
  canCancel = allowed('workorder.cancel'),
  canReopen = allowed('workorder.reopen')
const rows = ref<Page<Order>>({ items: [], total: 0, page: 1, size: 20 }),
  selected = ref<Order | null>(null)
const creating = ref(false)
const createDirty = ref(false),
  createBusy = ref(false)
const people = ref<{ userId: string; displayName: string; roleCode: string }[]>([])
const url = usePageQuery(),
  assignOpen = ref(false),
  peopleBusy = ref(false),
  reasonName = ref(''),
  reason = ref('')
const filters = reactive({
  priority: String(route.query.priority ?? ''),
  from: String(route.query.from ?? ''),
  to: String(route.query.to ?? ''),
})
const status = ref(String(route.query.status ?? '')),
  error = ref(''),
  busy = ref(false)
const assign = reactive({ assignedRepairerId: '', designatedAcceptorId: '', reason: '' }),
  repair = reactive({ recordType: 'DIAGNOSIS', content: '' })
const completion = ref(''),
  deviceResults = ref<Record<string, string>>({}),
  acceptance = reactive({ result: 'PASS', comment: '' })
const checks = reactive([
  { name: '逐台核查维修设备状态及业务数据', passed: false },
  { name: '确认处置结果符合工单预期', passed: false },
])
const operation = ref<Awaited<ReturnType<typeof checkWorkOperation>>>(null)
const recoverable = ref<{ operationId: string; state: string }[]>([])
async function restoreOperation(id: string) {
  await run(async () => {
    operation.value = await restoreWorkOperation(id)
  })
}
async function checkOperation() {
  await run(async () => {
    operation.value = await checkWorkOperation()
    if (operation.value?.state === 'COMMITTED') {
      await reload()
      if (operation.value.workOrderId) await open(operation.value.workOrderId)
    }
  })
}
async function retryOriginal() {
  await run(async () => {
    const result = await retryWorkOrderCommand()
    await reload()
    recoverable.value =
      await core<{ operationId: string; state: string }[]>('/workorder-operations')
    if (result?.workOrderId) await open(result.workOrderId)
    else if (selected.value) await open(selected.value.workOrderId)
  })
}
const isRepairer = computed(
  () =>
    !!selected.value &&
    selected.value.assignedRepairerId === me.value?.userId &&
    !!me.value?.permissionCodes.includes('workorder.repair.record'),
)
const isAcceptor = computed(
  () =>
    !!selected.value &&
    selected.value.designatedAcceptorId === me.value?.userId &&
    !isRepairer.value &&
    !!me.value?.permissionCodes.includes('workorder.acceptance.pass'),
)
const nextStep = computed(() => {
  const status = selected.value?.status
  if (status === 'CLOSED') return '本轮维修已完成独立验收，相关故障仍需核查关闭条件。'
  if (status === 'CANCELLED') return '工单已取消，可查看本次处置记录。'
  if (isRepairer.value)
    return status === 'ASSIGNED'
      ? '核对任务并接单，或说明原因拒接。'
      : status === 'VERIFYING'
        ? '已提交验收，等待独立验收人员核查。'
        : '记录诊断和处置结果，完成后提交独立验收。'
  if (isAcceptor.value && status === 'VERIFYING')
    return '逐台核查设备及维修证据，独立给出验收结论。'
  return status === 'OPEN'
    ? '安排维修人与独立验收人，开始任务协作。'
    : '跟踪当前处置进度；维修与独立验收由相应人员执行。'
})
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
const listing = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Order>>(
      '/workorders?' +
        query({
          page: rows.value.page,
          status: status.value,
          priority: filters.priority,
          from: filters.from ? new Date(filters.from).toISOString() : undefined,
          to: filters.to ? new Date(filters.to).toISOString() : undefined,
          deviceId: route.query.deviceId ? String(route.query.deviceId) : undefined,
          incidentId: route.query.incidentId
            ? String(route.query.incidentId)
            : String(route.query.issueKey ?? '').startsWith('incident:')
              ? String(route.query.issueKey).slice(9)
              : undefined,
        }),
      { signal },
    ),
  (r) => !r.items.length,
)
async function reload() {
  void url.update({ status: status.value, ...filters, page: rows.value.page }).catch(() => {})
  await listing.refresh()
  if (listing.data.value) rows.value = listing.data.value
}
const openingId = ref<string | null>(null)
let opening = 0
async function open(id: string) {
  const current = ++opening
  openingId.value = id
  try {
    const o = await core<Order>('/workorders/' + id)
    if (current !== opening) return
    selected.value = o
    assignOpen.value = false
    people.value = []
    assign.assignedRepairerId = o.assignedRepairerId ?? ''
    assign.designatedAcceptorId = o.designatedAcceptorId ?? ''
    assign.reason = ''
    completion.value = o.completionSummary ?? ''
    deviceResults.value = Object.fromEntries(o.deviceItems.map((d) => [d.deviceId, '']))
    checks.forEach((c) => (c.passed = false))
    acceptance.comment = ''
    void url.update({ id }).catch(() => {})
  } finally {
    if (current === opening) openingId.value = null
  }
}
async function readPeople() {
  if (!selected.value) return
  peopleBusy.value = true
  error.value = ''
  const readingOrder = selected.value.workOrderId
  try {
    const result = await core<typeof people.value>(
      '/workorder-assignees?' +
        query({ deviceIds: selected.value.deviceItems.map((d) => d.deviceId).join(',') }),
    )
    if (selected.value?.workOrderId !== readingOrder) return
    people.value = result
    assignOpen.value = true
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    peopleBusy.value = false
  }
}
function closeDetail() {
  openingId.value = null
  ++opening
  selected.value = null
  void url.update({ id: null })
}
async function act(action: string, body: object = {}) {
  const o = selected.value
  if (!o) return
  await run(async () => {
    await command('/workorders/' + o.workOrderId + '/' + action, {
      ...body,
      expectedVersion: o.version,
    })
    await open(o.workOrderId)
    await reload()
  })
}
function reasonAction(action: string) {
  reasonName.value = action
  reason.value = ''
}
async function confirmReason() {
  await act(reasonName.value, { reason: reason.value })
  if (!error.value) reasonName.value = ''
}
async function submit() {
  await act('submit-completion', {
    completionSummary: completion.value,
    deviceResults: Object.entries(deviceResults.value).map(([deviceId, result]) => ({
      deviceId,
      result,
    })),
    evidenceReferenceIds: [],
  })
}
onMounted(() =>
  run(async () => {
    await loadMe()
    rows.value.page = url.page.value
    await reload()
    recoverable.value =
      await core<{ operationId: string; state: string }[]>('/workorder-operations')
    if (
      canCreate.value &&
      !uncertainWorkOrder.value &&
      !recoverable.value.length &&
      (route.query.incidentId || route.query.issueKey || route.query.create === 'true')
    )
      creating.value = true
    if (route.query.id) await open(String(route.query.id))
  }),
)
watch(
  () => route.query.id,
  (id) => {
    if (typeof id === 'string' && id !== selected.value?.workOrderId) {
      creating.value = false
      createDirty.value = false
      void run(() => open(id))
    }
  },
)
</script>
<template>
  <div class="video-page workorder-page">
    <PageHeader
      ><button
        v-if="canCreate"
        class="primary"
        :disabled="!!uncertainWorkOrder"
        @click="creating = true"
      >
        <Plus :size="16" />创建维修工单</button
      ><RouterLink to="/agent-drafts">审阅 Agent 草稿</RouterLink
      ><button :disabled="busy" @click="run(reload)">
        <RefreshCw :size="15" />刷新
      </button></PageHeader
    >
    <p v-if="error" class="video-error" role="alert">{{ error }}</p>
    <section v-if="recoverable.length && !uncertainWorkOrder" class="video-panel">
      <h2>待核对的派修操作</h2>
      <p>有已受理的操作尚未核对，请先恢复原操作。</p>
      <button
        v-for="item in recoverable"
        :key="item.operationId"
        :disabled="busy"
        @click="restoreOperation(item.operationId)"
      >
        恢复并核对 · {{ label(item.state) }}
      </button>
    </section>
    <section v-if="uncertainWorkOrder" class="video-panel" aria-label="待核对的工单操作">
      <p class="video-notice">
        上一笔工单操作结果尚未确认。请先核对结果，避免重复提交；重试会使用原请求和原幂等键。
      </p>
      <p v-if="uncertainWorkOrder.operationId" class="video-muted">
        操作编号：{{ uncertainWorkOrder.operationId }}
      </p>
      <button v-if="uncertainWorkOrder.operationId" :disabled="busy" @click="checkOperation">
        查询操作状态
      </button>
      <button :disabled="busy" @click="retryOriginal">核对并重试原操作</button>
    </section>
    <p v-if="operation" class="video-muted" role="status">
      操作状态：{{ label(operation.state) }} · 核对时间 {{ formatTime(operation.checkedAt) }}
    </p>
    <section class="video-panel">
      <div class="panel-heading">
        <h2>
          <ClipboardList :size="18" />维修任务
          <span class="inline-count">{{ listing.data.value?.total ?? '—' }} 项</span>
        </h2>
      </div>
      <ReadState
        :status="listing.status.value"
        :error="listing.error.value"
        :updated-at="listing.snapshot.value?.meta.receivedAt"
        @retry="reload"
      />
      <form
        class="video-toolbar labeled-filters"
        @submit.prevent="
          () => {
            rows.page = 1
            reload()
          }
        "
      >
        <label
          >优先级<select v-model="filters.priority" aria-label="工单优先级">
            <option value="">全部优先级</option>
            <option v-for="p in ['P1', 'P2', 'P3', 'P4']" :key="p">{{ p }}</option>
          </select></label
        >
        <label
          >建单起始<input
            v-model="filters.from"
            type="datetime-local"
            aria-label="建单起始" /></label
        ><label
          >建单截止<input v-model="filters.to" type="datetime-local" aria-label="建单截止" /></label
        ><button>查询工单</button>
      </form>
      <div class="video-toolbar">
        <select
          v-model="status"
          aria-label="工单状态"
          @change="
            run(async () => {
              rows.page = 1
              await reload()
            })
          "
        >
          <option value="">全部状态</option>
          <option
            v-for="s in [
              'OPEN',
              'ASSIGNED',
              'ACCEPTED',
              'IN_PROGRESS',
              'VERIFYING',
              'RETURNED',
              'CLOSED',
              'CANCELLED',
            ]"
            :key="s"
            :value="s"
          >
            {{ label(s) }}
          </option>
        </select>
      </div>
      <div
        v-show="!listing.loading.value || !!listing.data.value"
        class="video-table-wrap data-reveal"
      >
        <table class="video-table responsive-records">
          <thead>
            <tr>
              <th>工单</th>
              <th>来源</th>
              <th>优先级</th>
              <th>状态</th>
              <th>设备数</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="o in rows.items" :key="o.workOrderId">
              <td class="record-identity">
                <strong class="table-title">{{ o.title }}</strong>
                <p class="video-muted">{{ o.workOrderNo }}</p>
              </td>
              <td data-label="来源">{{ label(o.sourceType) }}</td>
              <td data-label="优先级">
                <span class="priority" :class="{ urgent: o.priority === 'P1' }">{{
                  o.priority
                }}</span>
              </td>
              <td data-label="状态"><ValueBadge :value="o.status" /></td>
              <td data-label="设备数">{{ o.deviceItems.length }}</td>
              <td class="record-actions">
                <button
                  class="link"
                  :aria-busy="openingId === o.workOrderId"
                  @click="open(o.workOrderId).catch((e) => (error = e.message))"
                >
                  <span
                    v-if="openingId === o.workOrderId"
                    class="action-pending"
                    aria-hidden="true"
                  ></span
                  >查看与处置
                </button>
              </td>
            </tr>
            <tr v-if="listing.status.value === 'empty'">
              <td colspan="6" class="video-muted">
                暂无可见工单。维修或验收人员只能查看分派给自己的任务。
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="video-pager">
        <span>共 {{ rows.total }} 项</span
        ><button
          :disabled="busy || rows.page <= 1"
          @click="
            run(async () => {
              rows.page--
              await reload()
            })
          "
        >
          上一页</button
        ><button
          :disabled="busy || rows.page * rows.size >= rows.total"
          @click="
            run(async () => {
              rows.page++
              await reload()
            })
          "
        >
          下一页
        </button>
      </div>
    </section>
    <DetailDrawer
      v-if="selected"
      :title="selected.workOrderNo + ' · ' + selected.title"
      @close="closeDetail"
      ><p v-if="error" class="video-error" role="alert">{{ error }}</p>
      <section class="task-summary">
        <div class="task-summary-heading">
          <ValueBadge :value="selected.status" /><span class="video-muted"
            >第 {{ selected.workCycleNo }} 轮维修</span
          >
        </div>
        <h3>{{ selected.title }}</h3>
        <p><CircleDot :size="15" />{{ nextStep }}</p>
        <RouterLink
          v-if="allowed('agent.use').value"
          :to="{ path: '/assistant', query: { workOrderId: selected.workOrderId } }"
          >AI 辅助分析</RouterLink
        >
        <RouterLink
          v-if="selected.incidentId"
          :to="'/alarms?issueKey=incident:' + selected.incidentId"
          >查看来源故障</RouterLink
        >
      </section>
      <dl>
        <dt>维修周期</dt>
        <dd>第 {{ selected.workCycleNo }} 轮</dd>
        <dt>问题说明</dt>
        <dd>{{ selected.description }}</dd>
        <dt>预期结果</dt>
        <dd>{{ selected.expectedResult }}</dd>
        <dt>维修人</dt>
        <dd>{{ selected.assignedRepairerId ?? '待分派' }}</dd>
        <dt>验收人</dt>
        <dd>{{ selected.designatedAcceptorId ?? '待分派' }}</dd>
      </dl>
      <table class="video-table">
        <thead>
          <tr>
            <th>设备</th>
            <th>职责</th>
            <th>问题</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="d in selected.deviceItems" :key="d.deviceId">
            <td>{{ d.deviceNameSnapshot }} · {{ d.assetCodeSnapshot }}</td>
            <td>{{ d.deviceRole === 'MAIN' ? '主设备' : '关联设备' }}</td>
            <td>{{ d.issueDescription }}</td>
          </tr>
        </tbody>
      </table>
      <button
        v-if="
          (selected.status === 'OPEN' ? canAssign : canReassign) &&
          ['OPEN', 'ASSIGNED', 'ACCEPTED'].includes(selected.status)
        "
        :disabled="peopleBusy"
        @click="readPeople"
      >
        {{ peopleBusy ? '正在读取适用人员' : '安排 / 改派维修与验收人员' }}
      </button>
      <form
        v-if="
          assignOpen &&
          (selected.status === 'OPEN' ? canAssign : canReassign) &&
          ['OPEN', 'ASSIGNED', 'ACCEPTED'].includes(selected.status)
        "
        class="video-form"
        @submit.prevent="act(selected.status === 'OPEN' ? 'assign' : 'reassign', assign)"
      >
        <div class="video-grid">
          <label
            >维修人<select v-model="assign.assignedRepairerId" required>
              <option value="">请选择</option>
              <option
                v-for="p in people.filter((p) => p.roleCode === 'REPAIR_TECH')"
                :key="p.userId"
                :value="p.userId"
              >
                {{ p.displayName }}
              </option>
            </select></label
          ><label
            >独立验收人<select v-model="assign.designatedAcceptorId" required>
              <option value="">请选择</option>
              <option
                v-for="p in people.filter(
                  (p) =>
                    p.roleCode === 'ACCEPTANCE_STAFF' && p.userId !== assign.assignedRepairerId,
                )"
                :key="p.userId"
                :value="p.userId"
              >
                {{ p.displayName }}
              </option>
            </select></label
          >
        </div>
        <label v-if="selected.status !== 'OPEN'"
          >改派原因<textarea v-model="assign.reason" required maxlength="1000"></textarea></label
        ><button
          class="primary"
          :disabled="
            busy ||
            !!uncertainWorkOrder ||
            assign.assignedRepairerId === assign.designatedAcceptorId
          "
        >
          {{ selected.status === 'OPEN' ? '指派任务' : '保存改派' }}
        </button>
      </form>
      <div class="video-actions">
        <template v-if="isRepairer"
          ><button
            v-if="selected.status === 'ASSIGNED'"
            class="primary"
            :disabled="busy || !!uncertainWorkOrder"
            @click="act('accept')"
          >
            接单</button
          ><button
            v-if="selected.status === 'ASSIGNED'"
            :disabled="busy || !!uncertainWorkOrder"
            @click="reasonAction('decline')"
          >
            拒接并说明原因</button
          ><button
            v-if="['ACCEPTED', 'RETURNED'].includes(selected.status)"
            class="primary"
            :disabled="busy || !!uncertainWorkOrder"
            @click="act('start')"
          >
            开始维修
          </button></template
        ><button
          v-if="
            canCancel &&
            ['OPEN', 'ASSIGNED', 'ACCEPTED', 'IN_PROGRESS', 'RETURNED'].includes(selected.status)
          "
          class="danger"
          :disabled="busy || !!uncertainWorkOrder"
          @click="reasonAction('cancel')"
        >
          取消工单</button
        ><button
          v-if="canReopen && selected.status === 'CLOSED' && selected.sourceType === 'INCIDENT'"
          :disabled="busy || !!uncertainWorkOrder"
          @click="reasonAction('reopen')"
        >
          申请重开
        </button>
      </div>
      <div v-if="isRepairer && selected.status === 'IN_PROGRESS'" class="video-grid">
        <form
          class="video-form video-panel"
          @submit.prevent="act('repair-records', { ...repair, evidenceReferenceIds: [] })"
        >
          <h2>追加维修记录</h2>
          <select v-model="repair.recordType" aria-label="记录类型">
            <option v-for="t in ['DIAGNOSIS', 'ACTION', 'RESULT', 'NOTE']" :key="t" :value="t">
              {{ label(t) }}
            </option></select
          ><label
            >记录内容<textarea v-model="repair.content" required maxlength="4000"></textarea></label
          ><button :disabled="busy || !!uncertainWorkOrder">保存记录</button>
        </form>
        <form class="video-form video-panel" @submit.prevent="submit">
          <h2>提交独立验收</h2>
          <label>完工总结<textarea v-model="completion" required maxlength="4000"></textarea></label
          ><label v-for="d in selected.deviceItems" :key="d.deviceId"
            >{{ d.deviceNameSnapshot }} 的处置结果<textarea
              v-model="deviceResults[d.deviceId]"
              required
              maxlength="2000"
            ></textarea></label
          ><button class="primary" :disabled="busy || !!uncertainWorkOrder">提交验收</button>
        </form>
      </div>
      <form
        v-if="isAcceptor && selected.status === 'VERIFYING'"
        class="video-form video-panel"
        @submit.prevent="
          act('acceptance', { ...acceptance, checkItems: checks, evidenceReferenceIds: [] })
        "
      >
        <h2>独立验收</h2>
        <p>{{ selected.completionSummary }}</p>
        <label v-for="c in checks" :key="c.name"
          ><span><input v-model="c.passed" type="checkbox" /> {{ c.name }}</span></label
        ><label
          >验收结果<select v-model="acceptance.result">
            <option value="PASS">通过并关闭工单</option>
            <option value="RETURN">退回继续维修</option>
          </select></label
        ><label
          >验收说明<textarea
            v-model="acceptance.comment"
            required
            maxlength="1000"
          ></textarea></label
        ><button
          class="primary"
          :disabled="
            busy ||
            !!uncertainWorkOrder ||
            (acceptance.result === 'PASS' && checks.some((c) => !c.passed))
          "
        >
          提交验收结果
        </button>
      </form>
      <div class="video-grid">
        <section>
          <h2>维修记录</h2>
          <div v-for="r in selected.repairRecords" :key="r.recordId" class="video-timeline">
            <p>{{ label(r.recordType) }} · {{ r.content }}</p>
            <span class="video-muted">{{ r.operatorId }} · {{ formatTime(r.recordedAt) }}</span>
          </div>
        </section>
        <section>
          <h2>验收记录</h2>
          <div v-for="a in selected.acceptanceRecords" :key="a.acceptanceId" class="video-timeline">
            <p>第 {{ a.workCycleNo }} 轮 · {{ label(a.result) }} · {{ a.comment }}</p>
            <span class="video-muted">{{ a.acceptorId }} · {{ formatTime(a.acceptedAt) }}</span>
          </div>
        </section>
      </div>
      <details>
        <summary>操作历史</summary>
        <div v-for="(h, i) in selected.statusHistory" :key="i" class="video-timeline">
          <p>{{ h.action }} → {{ label(h.toStatus) }} · {{ h.remark }}</p>
          <span class="video-muted">{{ h.actor }} · {{ formatTime(h.createdAt) }}</span>
        </div>
      </details>
    </DetailDrawer>
    <DetailDrawer
      v-if="reasonName"
      :title="'核对操作：' + label(reasonName)"
      :dirty="!!reason"
      @close="reasonName = ''"
      ><form class="video-form" @submit.prevent="confirmReason">
        <p>将对 {{ selected?.workOrderNo }} 执行操作，请核对当前状态与后果。</p>
        <label>原因<textarea v-model="reason" required maxlength="1000"></textarea></label>
        <p v-if="error" class="video-error">{{ error }}</p>
        <button :disabled="busy || !!uncertainWorkOrder">确认操作</button>
      </form></DetailDrawer
    >
    <DetailDrawer
      v-if="creating"
      title="安排维修"
      wide
      :dirty="createDirty"
      :busy="createBusy"
      @close="creating = false"
      ><WorkOrderCreate
        :incident-id="route.query.incidentId ? String(route.query.incidentId) : undefined"
        :issue-key="route.query.issueKey ? String(route.query.issueKey) : undefined"
        @dirty-change="createDirty = $event"
        @busy-change="createBusy = $event"
        @pending="creating = false"
        @created="
          async (id) => {
            creating = false
            await open(id)
            await reload()
          }
        "
    /></DetailDrawer>
  </div>
</template>
