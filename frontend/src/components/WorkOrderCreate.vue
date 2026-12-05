<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, reactive, ref, watch } from 'vue'
import DevicePicker from './DevicePicker.vue'
import {
  allowed,
  command,
  core,
  issuePath,
  uncertainWorkOrder,
  label,
  type Device,
  type Issue,
} from '../video'
const props = defineProps<{ incidentId?: string; issueKey?: string; deviceId?: string }>()
const emit = defineEmits<{
  created: [id: string]
  pending: []
  dirtyChange: [value: boolean]
  busyChange: [value: boolean]
}>()
const selectedIds = ref<string[]>([]),
  mainId = ref(''),
  devices = ref<Device[]>([]),
  issue = ref<Issue | null>(null),
  error = ref(''),
  busy = ref(false),
  loaded = ref(false),
  split = ref(false)
watch(
  selectedIds,
  (ids) => {
    if (!ids.includes(mainId.value)) mainId.value = ids.length === 1 ? ids[0]! : ''
  },
  { deep: true },
)
const sourceKey = computed(
  () => props.issueKey ?? (props.incidentId ? 'incident:' + props.incidentId : ''),
)
const form = reactive({
  title: '',
  description: '',
  expectedResult: '设备恢复正常运行，并完成现场核查',
  workCategory: '设备维修',
  priority: 'P3',
  priorityReason: '',
  dueAt: '',
})
const sourceValid = computed(
  () =>
    !sourceKey.value ||
    (!!issue.value &&
      ['TODO', 'IN_PROGRESS'].includes(issue.value.stage) &&
      (canConfirm.value || ['OPEN', 'PROCESSING'].includes(issue.value.nativeStatus)) &&
      issue.value.workOrdersAvailability === 'AVAILABLE' &&
      !issue.value.workOrderProgress?.pending),
)
const hasOrders = computed(() => !!issue.value?.workOrderProgress?.total)
const canConfirm = allowed('incident.review')
let initial = ''
const fingerprint = () => JSON.stringify([form, selectedIds.value, mainId.value])
watch(
  [form, selectedIds, mainId],
  () => {
    if (loaded.value) emit('dirtyChange', fingerprint() !== initial)
  },
  { deep: true },
)
watch(busy, (value) => emit('busyChange', value))
onBeforeUnmount(() => {
  emit('dirtyChange', false)
  emit('busyChange', false)
})
async function submit() {
  if (busy.value || !sourceValid.value) return
  if (
    !selectedIds.value.length ||
    selectedIds.value.length > 100 ||
    !selectedIds.value.includes(mainId.value)
  ) {
    error.value = '请选择维修设备，并明确指定一台主设备'
    return
  }
  busy.value = true
  error.value = ''
  const order = {
    ...form,
    dueAt: form.dueAt ? new Date(form.dueAt).toISOString() : null,
    sourceType: 'MANUAL',
    incidentId: null,
    deviceItems: selectedIds.value.map((id) => ({
      deviceId: id,
      deviceRole: id === mainId.value ? 'MAIN' : 'RELATED',
      issueDescription: form.description,
    })),
  }
  try {
    const result =
      sourceKey.value && canConfirm.value
        ? await command<{ workOrderId: string }>('/workorder-requests/from-issue', {
            issueKey: sourceKey.value,
            expectedVersion: issue.value!.version,
            reason: '主管确认安排维修：' + form.title,
            order,
          })
        : await command<{ workOrderId: string }>(
            '/workorders',
            sourceKey.value
              ? { ...order, sourceType: 'INCIDENT', incidentId: issue.value!.sourceId }
              : order,
          )
    emit('dirtyChange', false)
    emit('created', result.workOrderId)
  } catch (e) {
    error.value = (e as Error).message
    if (uncertainWorkOrder.value) emit('pending')
  } finally {
    busy.value = false
  }
}
onMounted(async () => {
  try {
    if (sourceKey.value) {
      issue.value = await core<Issue>(issuePath(sourceKey.value))
      const source = issue.value
      form.title = source.title
      form.priority = source.priority
      form.description =
        source.title +
        '；位置：' +
        [...new Set(source.devices.map((d) => d.areaPath || '位置待核查'))].join('、') +
        '；影响设备：' +
        source.devices.map((d) => d.name).join('、')
      selectedIds.value = source.devices.map((d) => d.deviceId)
    } else if (props.deviceId) {
      const selected = await core<Device>('/devices/' + encodeURIComponent(props.deviceId))
      devices.value = [selected]
      selectedIds.value = [selected.deviceId]
    }
    if (selectedIds.value.length === 1) mainId.value = selectedIds.value[0]!

    await Promise.resolve()
    initial = fingerprint()
    loaded.value = true
  } catch (e) {
    error.value = (e as Error).message
  }
})
</script>
<template>
  <p v-if="error" class="video-error" role="alert">{{ error }}</p>
  <p v-if="sourceKey && !loaded" class="video-notice">正在核查异常来源与维修进度…</p>
  <section v-if="hasOrders && !split" class="video-form">
    <h3>已有维修安排</h3>
    <ul class="issue-device-list">
      <li v-for="order in issue?.detail?.workOrders" :key="order.workOrderId">
        <RouterLink :to="{ path: '/workorders', query: { id: String(order.workOrderId) } }">{{
          order.workOrderNo
        }}</RouterLink><span>{{ label(order.status) }}</span>
      </li>
    </ul>
    <p>需要另行安排不同范围的维修时，可拆分创建。</p>
    <button :disabled="!sourceValid" @click="split = true">拆分创建另一张工单</button>
  </section>
  <form v-else-if="loaded" class="video-form workorder-compact-form" @submit.prevent="submit">
    <p v-if="issue" class="video-notice">{{ issue.title }} · {{ issue.affectedCount }} 台设备</p>
    <p v-if="!sourceValid" class="video-notice">
      来源状态已变更或派修操作尚未核对，请返回异常详情重新核查。
    </p>
    <label>维修任务<input v-model="form.title" required maxlength="160" /></label>
    <DevicePicker v-model="selectedIds" multiple label="维修设备" @resolved="devices = $event" />
    <label
      >主设备<select v-model="mainId" required aria-label="主设备">
        <option value="">请人工选择主设备</option>
        <option
          v-for="d in devices.filter((d) => selectedIds.includes(d.deviceId))"
          :key="d.deviceId"
          :value="d.deviceId"
        >
          {{ d.name }} · {{ d.assetCode }}
        </option>
      </select></label
    >
    <label>故障现象与位置<textarea v-model="form.description" required maxlength="4000" /></label>
    <label>维修完成要求<textarea v-model="form.expectedResult" required maxlength="2000" /></label>
    <div class="workorder-form-row">
      <label
        >优先级<select v-model="form.priority">
          <option v-for="p in ['P1', 'P2', 'P3', 'P4']" :key="p">{{ p }}</option>
        </select></label
      ><label>计划完成时间<input v-model="form.dueAt" type="datetime-local" /></label>
    </div>
    <label v-if="issue && form.priority !== issue.priority"
      >调整优先级的原因<textarea v-model="form.priorityReason" required maxlength="1000" />
    </label>
    <details>
      <summary>其他要求</summary>
      <label>维修类别<input v-model="form.workCategory" required maxlength="64" /></label>
    </details>
    <p v-if="sourceKey" class="video-muted">
      提交后确认本次异常需要处置并创建工单，随后安排维修人与独立验收人。
    </p>
    <button class="primary" :disabled="busy || !sourceValid || !!uncertainWorkOrder">
      {{ busy ? '正在确认并创建' : '确认安排维修' }}
    </button>
  </form>
</template>
<style scoped>
.workorder-form-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 20px;
}
.workorder-compact-form details label {
  margin-top: 16px;
}
</style>
