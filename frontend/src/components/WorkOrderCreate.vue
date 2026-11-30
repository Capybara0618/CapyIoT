<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import DevicePicker from './DevicePicker.vue'
import { command, core, uncertainWorkOrder, type Device, type Incident } from '../video'
const props = defineProps<{ incidentId?: string }>()
const emit = defineEmits<{ created: [id: string]; pending: [] }>()
const step = ref(1),
  selectedIds = ref<string[]>([]),
  mainId = ref(''),
  devices = ref<Device[]>([]),
  incident = ref<Incident | null>(null),
  error = ref(''),
  busy = ref(false)
const form = reactive({
  title: '',
  description: '',
  expectedResult: '',
  workCategory: '设备维修',
  priority: 'P3',
  priorityReason: '',
  dueAt: '',
})
const sourceValid = computed(
  () =>
    !props.incidentId ||
    (!!incident.value && ['OPEN', 'PROCESSING'].includes(incident.value.status)),
)
const body = () => ({
  ...form,
  dueAt: form.dueAt ? new Date(form.dueAt).toISOString() : null,
  sourceType: props.incidentId ? 'INCIDENT' : 'MANUAL',
  incidentId: props.incidentId ?? null,
  deviceItems: selectedIds.value.map((id) => ({
    deviceId: id,
    deviceRole: id === mainId.value ? 'MAIN' : 'RELATED',
    issueDescription: form.description,
  })),
})
async function next() {
  error.value = ''
  if (!sourceValid.value) {
    error.value = '来源故障尚未研判、不可新建或不可见'
    return
  }
  if (
    !selectedIds.value.length ||
    selectedIds.value.length > 100 ||
    !selectedIds.value.includes(mainId.value)
  ) {
    error.value = '请选择1至100台维修设备，并从选中设备中明确指定一台主设备'
    return
  }
  step.value++
}
async function submit() {
  if (busy.value || !sourceValid.value) return
  busy.value = true
  error.value = ''
  try {
    await core('/workorders/validate', { method: 'POST', body: JSON.stringify(body()) })
    const result = await command<{ workOrderId: string }>('/workorders', body())
    emit('created', result.workOrderId)
  } catch (e) {
    error.value = (e as Error).message
    if (uncertainWorkOrder.value) emit('pending')
  } finally {
    busy.value = false
  }
}
onMounted(async () => {
  if (!props.incidentId) return
  try {
    incident.value = await core<Incident>('/incidents/' + encodeURIComponent(props.incidentId))
    form.title = incident.value.title
    form.priority = incident.value.priority
    form.description = '核查并处置关联故障：' + incident.value.incidentNo
    selectedIds.value = [
      ...new Set(incident.value.anomalyLinks?.map((a) => a.deviceId) ?? []),
    ] /* A candidate root must not silently become the chosen main device. */
  } catch (e) {
    error.value = (e as Error).message
  }
})
</script>
<template>
  <ol class="task-stepper" aria-label="创建工单步骤">
    <li
      v-for="(name, index) in ['设备范围', '维修要求', '核对创建']"
      :key="name"
      :class="{ current: step === index + 1, done: step > index + 1 }"
      :aria-current="step === index + 1 ? 'step' : undefined"
    >
      <span>{{ index + 1 }}</span
      >{{ name }}
    </li>
  </ol>
  <p class="video-muted">
    来源：{{ incident?.incidentNo ?? (incidentId ? '正在核查故障' : '独立工单') }} · 第 {{ step }} /
    3 步
  </p>
  <p v-if="error" class="video-error" role="alert">{{ error }}</p>
  <section v-if="step === 1" class="video-form">
    <h3>来源与设备范围</h3>
    <p class="video-notice">
      候选上游仅作线索，请人工核对主设备。设备可跨页搜索，单张工单最多100台。
    </p>
    <DevicePicker
      v-model="selectedIds"
      multiple
      label="维修设备"
      @resolved="devices = $event"
    /><label
      >主设备<select v-model="mainId" required aria-label="主设备">
        <option value="">请明确选择</option>
        <option v-for="d in devices" :key="d.deviceId" :value="d.deviceId">
          {{ d.name }} · {{ d.assetCode }}
        </option>
      </select></label
    ><button class="primary" @click="next">填写维修要求</button>
  </section>
  <form v-else-if="step === 2" class="video-form" @submit.prevent="next">
    <h3>维修要求</h3>
    <label>标题<input v-model="form.title" required maxlength="160" /></label
    ><label>维修类别<input v-model="form.workCategory" required maxlength="64" /></label
    ><label
      >问题描述<textarea v-model="form.description" required maxlength="4000"></textarea></label
    ><label
      >预期结果<textarea v-model="form.expectedResult" required maxlength="2000"></textarea></label
    ><label
      >优先级<select v-model="form.priority">
        <option v-for="p in ['P1', 'P2', 'P3', 'P4']" :key="p">{{ p }}</option>
      </select></label
    ><label v-if="incident && form.priority !== incident.priority"
      >覆盖故障优先级的原因<textarea
        v-model="form.priorityReason"
        required
        maxlength="1000"
      ></textarea></label
    ><label>计划完成时间（可选）<input v-model="form.dueAt" type="datetime-local" /></label>
    <div class="video-actions form-actions">
      <button type="button" @click="step = 1">返回设备范围</button
      ><button class="primary">核对最终内容</button>
    </div>
  </form>
  <section v-else class="video-form">
    <h3>核对并创建</h3>
    <dl>
      <dt>标题</dt>
      <dd>{{ form.title }}</dd>
      <dt>维修设备</dt>
      <dd v-for="d in devices" :key="d.deviceId">
        {{ d.name }} · {{ d.assetCode }} · {{ mainId === d.deviceId ? '主设备' : '关联设备' }}
      </dd>
      <dt>问题描述</dt>
      <dd>{{ form.description }}</dd>
      <dt>预期结果</dt>
      <dd>{{ form.expectedResult }}</dd>
      <dt>优先级</dt>
      <dd>{{ form.priority }}</dd>
    </dl>
    <p>创建后再安排维修人与独立验收人。尚未取得正式回执前不会显示工单号。</p>
    <p v-if="uncertainWorkOrder" class="video-notice">
      上一笔操作结果待核对，请返回工单页核对原操作，勿重复新建。
    </p>
    <div class="video-actions form-actions">
      <button :disabled="busy" @click="step = 2">返回修改</button
      ><button class="primary" :disabled="busy || !!uncertainWorkOrder" @click="submit">
        {{ busy ? '正在核对并创建' : '确认创建正式工单' }}
      </button>
    </div>
  </section>
</template>
