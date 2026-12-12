<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { type Evidence, label } from '../video'
import { formatTime } from '../domain'
import { redactedPayload } from '../presentation'
import DeviceReference from './DeviceReference.vue'
const props = defineProps<{
  evidence: Evidence[]
  links?: { anomalyId: string; deviceId: string }[]
}>()
const selected = defineModel<string[]>('selected')
function payload(e: Evidence): Record<string, unknown> {
  try {
    const value = typeof e.summaryJson === 'string' ? JSON.parse(e.summaryJson) : e.summaryJson
    return value && typeof value === 'object' && !Array.isArray(value) ? value : {}
  } catch {
    return {}
  }
}
const groups = computed(() => {
  const map = new Map<
    string,
    { key: string; deviceId: string; title: string; records: Evidence[] }
  >()
  for (const e of props.evidence) {
    const p = payload(e)
    const deviceId =
      typeof p.deviceId === 'string'
        ? p.deviceId
        : (props.links?.find((l) => l.anomalyId === e.anomalyId)?.deviceId ?? '')
    const type = typeof p.anomalyType === 'string' ? p.anomalyType : ''
    const key = JSON.stringify([
      deviceId,
      type,
      p.resourceKey,
      e.anomalyId,
      e.evidenceType,
      !deviceId || !type ? e.evidenceId : '',
    ])
    if (!map.has(key))
      map.set(key, {
        key,
        deviceId,
        title: `${type ? label(type) : '设备记录'} · ${e.evidenceType === 'RECOVERY' ? '恢复' : e.evidenceType === 'OBSERVATION' ? '异常观测' : '证据'}`,
        records: [],
      })
    map.get(key)!.records.push(e)
  }
  for (const g of map.values())
    g.records.sort((a, b) => (Date.parse(a.receivedAt) || 0) - (Date.parse(b.receivedAt) || 0))
  return [...map.values()]
})
const page = ref(1),
  limits = ref<Record<string, number>>({})
const visible = computed(() => groups.value.slice((page.value - 1) * 6, page.value * 6))
watch(
  () => props.evidence,
  () => {
    page.value = 1
    limits.value = {}
  },
)
function showMore(key: string) {
  limits.value[key] = (limits.value[key] ?? 5) + 5
}
function technical(e: Evidence) {
  let summary = e.summaryJson
  if (typeof summary === 'string') {
    try {
      summary = JSON.parse(summary)
    } catch {
      /* Retain unparseable text as escaped text. */
    }
  }
  return JSON.stringify(
    redactedPayload({
      evidenceId: e.evidenceId,
      eventId: e.eventId,
      anomalyId: e.anomalyId,
      evidenceType: e.evidenceType,
      summary,
    }),
    null,
    2,
  )
}
</script>
<template>
  <div class="incident-evidence-groups">
    <p v-if="!evidence.length" class="video-muted">暂无观测证据。</p>
    <details v-for="group in visible" :key="group.key" class="incident-evidence-group">
      <summary>
        <span
          ><strong>{{ group.title }}</strong
          ><span>{{ group.records.length }} 条记录</span></span
        ><span class="incident-evidence-device"
          ><DeviceReference v-if="group.deviceId" :device-id="group.deviceId" :link="false" /><span
            v-else
            >设备未标注</span
          ></span
        ><span class="incident-evidence-range"
          >首次接收 {{ formatTime(group.records[0]!.receivedAt) }}<br />最近接收
          {{ formatTime(group.records.at(-1)!.receivedAt) }}</span
        >
      </summary>
      <div
        v-for="e in group.records.slice(0, limits[group.key] ?? 5)"
        :key="e.evidenceId"
        class="incident-evidence-record"
      >
        <label v-if="selected" class="evidence-choice">
          <input
            v-model="selected"
            :value="e.evidenceId"
            type="checkbox"
            :disabled="selected.length >= 100 && !selected.includes(e.evidenceId)"
          />
          选作根因依据
        </label>
        <dl>
          <div>
            <dt>发生时间</dt>
            <dd>{{ formatTime(e.occurredAt ?? null) }}</dd>
          </div>
          <div>
            <dt>接收时间</dt>
            <dd>{{ formatTime(e.receivedAt) }}</dd>
          </div>
        </dl>
        <details>
          <summary>原始证据与定位信息</summary>
          <pre>{{ technical(e) }}</pre>
        </details>
      </div>
      <button
        v-if="group.records.length > (limits[group.key] ?? 5)"
        type="button"
        class="link"
        @click="showMore(group.key)"
      >
        再显示 5 条记录
      </button>
    </details>
    <nav v-if="groups.length > 6" class="video-pager" aria-label="证据分组分页">
      <span>共 {{ groups.length }} 组</span
      ><button :disabled="page <= 1" @click="page--">上一组证据</button
      ><button :disabled="page * 6 >= groups.length" @click="page++">下一组证据</button>
    </nav>
  </div>
</template>
<style scoped>
.video-page label.evidence-choice {
  display: inline-flex;
  align-items: center;
  cursor: pointer;
  color: var(--accent);
  font-weight: 500;
}
</style>
