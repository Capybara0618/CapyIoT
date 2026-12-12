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
  disposition = ref(''),
  busy = ref(false),
  error = ref('')
const names: Record<string, string> = {
  STATE: '处理记录是否允许结束',
  ANOMALIES: '设备异常是否已恢复',
  RESERVATIONS: '派修操作是否已核对',
  WORKORDERS: '维修与验收是否已完成',
  OBSERVATIONS: '设备观测是否充分',
}
watch([reason, disposition], () => emit('dirtyChange', !!reason.value || !!disposition.value), {
  immediate: true,
})
watch(busy, (value) => emit('busyChange', value), { immediate: true })
onBeforeUnmount(() => {
  emit('dirtyChange', false)
  emit('busyChange', false)
})
async function close() {
  const snapshot = read.data.value
  if (!snapshot?.eligible || busy.value || !reason.value.trim() || !disposition.value.trim()) return
  busy.value = true
  error.value = ''
  try {
    await command('/incidents/' + props.incidentId + '/close', {
      expectedVersion: snapshot.incidentVersion,
      reason: reason.value.trim(),
      resolvedDisposition: disposition.value.trim(),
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
    <h3>确认处理结果</h3>
    <ReadState :status="read.status.value" :error="read.error.value" @retry="read.refresh()" />
    <p v-if="read.data.value?.eligible" class="video-notice">
      设备与维修记录已满足结束条件，请填写处理结果。
    </p>
    <ul v-else-if="read.data.value" class="issue-closure-blockers" aria-live="polite">
      <li v-for="c in read.data.value.checks.filter((c) => c.status !== 'PASS')" :key="c.code">
        <strong>{{ names[c.code] ?? '处理条件' }}</strong>
        <div>{{ c.reason || (c.status === 'UNKNOWN' ? '暂时无法核实' : '尚未满足') }}</div>
      </li>
    </ul>
    <details>
      <summary>查看核查详情</summary>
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
    </details>
    <button type="button" :disabled="read.loading.value" @click="read.refresh()">重新核查</button>
    <p v-if="read.data.value && !read.data.value.eligible">完成以上事项后可重新核查。</p>
    <form class="video-form" @submit.prevent="close">
      <label
        >处置结果<input
          v-model="disposition"
          required
          maxlength="64"
          placeholder="填写实际处理情况"
      /></label>
      <label
        >确认依据<textarea
          v-model="reason"
          required
          maxlength="1000"
          placeholder="记录核查时间、方法和结果"
        ></textarea>
      </label>
      <p v-if="error" class="video-error" role="alert">{{ error }}</p>
      <button
        class="primary"
        :disabled="
          busy ||
          read.loading.value ||
          !read.data.value?.eligible ||
          !disposition.trim() ||
          !reason.trim()
        "
      >
        {{ busy ? '正在核查并提交' : '确认结束处理' }}
      </button>
    </form>
  </section>
</template>
