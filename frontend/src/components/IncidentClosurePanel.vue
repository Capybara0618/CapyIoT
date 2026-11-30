<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { requestSnapshot } from '../api'
import { command } from '../video'
import { useScopedRead } from '../composables/useScopedRead'
import ReadState from './ReadState.vue'
const props = defineProps<{ incidentId: string }>()
const emit = defineEmits<{
  closed: []
  dirtyChange: [value: boolean]
  busyChange: [value: boolean]
}>()
interface Check {
  code: string
  status: 'PASS' | 'BLOCKED' | 'UNKNOWN'
  reason: string
  sourceCheckedAt: string
}
interface Closure {
  incidentId: string
  incidentVersion: number
  checkedAt: string
  eligible: boolean
  checks: Check[]
}
const read = useScopedRead((signal) =>
  requestSnapshot<Closure>(
    '/incidents/' + encodeURIComponent(props.incidentId) + '/closure-check',
    { signal, cache: 'no-store' },
  ),
)
const reason = ref(''),
  disposition = ref('现场处置完成并核查恢复'),
  busy = ref(false),
  error = ref('')
const names: Record<string, string> = {
  STATE: '故障状态与门禁',
  ANOMALIES: '活动异常',
  RESERVATIONS: '待核对建单操作',
  WORKORDERS: '关联工单与操作终态',
  OBSERVATIONS: '权威观测覆盖',
}
watch(
  [reason, disposition],
  () => emit('dirtyChange', !!reason.value || disposition.value !== '现场处置完成并核查恢复'),
  { immediate: true },
)
watch(busy, (value) => emit('busyChange', value), { immediate: true })
onBeforeUnmount(() => {
  emit('dirtyChange', false)
  emit('busyChange', false)
})
async function close() {
  const snapshot = read.data.value
  if (!snapshot?.eligible || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await command('/incidents/' + props.incidentId + '/close', {
      expectedVersion: snapshot.incidentVersion,
      reason: reason.value,
      resolvedDisposition: disposition.value,
    })
    emit('closed')
  } catch (e) {
    error.value = (e as Error).message
    await read.refresh()
  } finally {
    busy.value = false
  }
}
onMounted(() => void read.refresh())
</script>
<template>
  <section class="closure-check">
    <h3>核查并关闭故障</h3>
    <p class="video-notice">
      验收通过不代表故障满足关闭条件。核查是只读快照，实际提交仍由服务端重新校验。
    </p>
    <ReadState :status="read.status.value" :error="read.error.value" @retry="read.refresh()" />
    <p v-if="read.data.value" class="video-muted">
      本次权威核查：{{ new Date(read.data.value.checkedAt).toLocaleString() }}
    </p>
    <table class="video-table">
      <thead>
        <tr>
          <th>条件</th>
          <th>结果</th>
          <th>说明</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="c in read.data.value?.checks" :key="c.code">
          <td>{{ names[c.code] ?? c.code }}</td>
          <td>
            {{ c.status === 'PASS' ? '已满足' : c.status === 'BLOCKED' ? '未满足' : '无法核实' }}
          </td>
          <td>
            {{ c.reason }}<small>{{ new Date(c.sourceCheckedAt).toLocaleString() }}</small>
          </td>
        </tr>
      </tbody>
    </table>
    <button type="button" :disabled="read.loading.value" @click="read.refresh()">重新核查</button>
    <p v-if="read.data.value && !read.data.value.eligible">
      当前不能关闭，请处理活动异常、未完成工单或待核对操作；服务暂不可用时应等待核查。
    </p>
    <form class="video-form" @submit.prevent="close">
      <label>处置结果<input v-model="disposition" required maxlength="64" /></label
      ><label>关闭依据<textarea v-model="reason" required maxlength="1000"></textarea></label>
      <p v-if="error" class="video-error" role="alert">{{ error }}</p>
      <button class="primary" :disabled="busy || read.loading.value || !read.data.value?.eligible">
        {{ busy ? '正在权威核查并提交' : '确认关闭故障' }}
      </button>
    </form>
  </section>
</template>
