<script setup lang="ts">
import { computed } from 'vue'
import { ScanSearch, ChevronRight } from 'lucide-vue-next'
import { formatTime } from '../domain'
import type { Issue } from '../video'
import IncidentEvidenceGroups from './IncidentEvidenceGroups.vue'

const props = defineProps<{ issue: Issue }>()
const diagnosis = computed(() => props.issue.detail?.diagnosis)
const target = computed(() => {
  const d = diagnosis.value
  if (!d || ['INSUFFICIENT', 'RECOVERED'].includes(d.kind)) return
  return props.issue.devices.find((item) => item.deviceId === d.priorityDeviceId)
})
const evidence = computed(() => {
  const ids = new Set(diagnosis.value?.evidenceIds)
  return props.issue.detail?.evidenceReferences?.filter((item) => ids.has(item.evidenceId)) ?? []
})
const labels = {
  UPSTREAM: '上联链路',
  DEVICE: '设备连接',
  STREAM: '视频取流',
  RECORDING: '录像存储',
  INSUFFICIENT: '信息待补充',
  RECOVERED: '恢复核查',
}
</script>
<template>
  <section
    v-if="
      diagnosis &&
      issue.nativeStatus !== 'REJECTED' &&
      issue.detail?.rootCauseStatus !== 'CONFIRMED'
    "
    class="diagnosis"
    aria-label="排查建议"
  >
    <header>
      <ScanSearch :size="17" aria-hidden="true" />
      <h3>排查建议</h3>
      <span>{{ labels[diagnosis.kind] }}</span>
    </header>
    <p>{{ diagnosis.summary }}</p>
    <RouterLink
      v-if="target"
      class="target"
      :to="{ path: '/devices', query: { id: target.deviceId } }"
    >
      <span>优先核查</span><strong>{{ target.name }}</strong
      ><ChevronRight :size="15" aria-hidden="true" />
    </RouterLink>
    <p v-for="note in diagnosis.counterEvidence" :key="note" class="caution">{{ note }}</p>
    <ol v-if="diagnosis.nextSteps.length">
      <li v-for="step in diagnosis.nextSteps" :key="step">{{ step }}</li>
    </ol>
    <footer>
      <span v-if="diagnosis.observedAt">末次观测 {{ formatTime(diagnosis.observedAt) }}</span>
      <span>仅供排查，根因需人工确认</span>
    </footer>
    <details v-if="diagnosis.supportingEvidence.length || evidence.length">
      <summary>查看判断依据</summary>
      <ul v-if="diagnosis.supportingEvidence.length">
        <li v-for="reason in diagnosis.supportingEvidence" :key="reason">{{ reason }}</li>
      </ul>
      <IncidentEvidenceGroups
        v-if="evidence.length"
        :evidence="evidence"
        :links="issue.detail?.anomalyLinks"
      />
    </details>
  </section>
</template>
<style scoped>
.diagnosis {
  background: linear-gradient(122deg, var(--surface-tint), var(--panel));
  border: 1px solid var(--border);
  border-radius: var(--radius-panel);
  padding: 16px;
  line-height: 1.65;
  overflow-wrap: anywhere;
  font-size: var(--type-body);
}
header,
footer,
.target {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
header,
.target,
summary,
li::marker {
  color: var(--accent-hover);
}
header h3 {
  font-size: 15px;
  margin: 0;
}
header span {
  font-size: var(--type-label);
  margin-left: auto;
  font-weight: 500;
}
p {
  margin: 8px 0;
}
.target {
  width: fit-content;
  padding: 5px 10px;
  border-radius: 9px;
  background: var(--panel);
  font-size: var(--type-list);
  border: 1px solid var(--border);
}
.caution {
  color: var(--warning);
  border-left: 2px solid currentColor;
  padding-left: 10px;
}
ol,
ul {
  margin: 10px 0;
  padding-left: 20px;
}
footer {
  justify-content: space-between;
  color: var(--text-muted);
  font-size: var(--type-label);
  gap: 2px 12px;
}
details {
  margin-top: 10px;
  border-top: 1px solid var(--border);
  padding-top: 9px;
}
summary {
  cursor: pointer;
  font-size: var(--type-list);
  font-weight: 500;
}
</style>
