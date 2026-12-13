<script setup lang="ts">
import { computed } from 'vue'
import { Network } from 'lucide-vue-next'
import { formatTime } from '../domain'
import type { Issue } from '../video'

const props = defineProps<{ issue: Issue }>()
const devices = computed(() => new Map(props.issue.devices.map((d) => [d.deviceId, d.name])))
const candidates = computed(() => props.issue.detail?.correlationCandidates ?? [])
const clueNumbers = computed(() => {
  const numbers = new Map<string, number>()
  for (const candidate of candidates.value) {
    for (const clue of candidate.lateClues ?? []) {
      if (!numbers.has(clue.deviceId)) numbers.set(clue.deviceId, numbers.size + 1)
    }
  }
  return numbers
})
function interval(seconds?: number) {
  if (seconds == null || !Number.isFinite(seconds)) return '时间差未知'
  if (seconds === 0) return '与上游同时'
  return (seconds < 0 ? '比上游早 ' : '比上游晚 ') + Math.abs(seconds) + ' 秒'
}
</script>
<template>
  <section
    v-if="candidates.length || issue.detail?.rootCauseStatus === 'CONFIRMED'"
    class="correlation"
    aria-label="故障关联依据"
  >
    <h3><Network :size="17" />关联依据</h3>
    <div v-for="item in candidates" :key="item.candidateId" class="candidate">
      <p>
        候选上游
        <strong>{{ devices.get(item.candidateRootDeviceId ?? '') ?? '设备信息待核实' }}</strong>
        <span v-if="item.windowSeconds"> · 关联窗口 {{ item.windowSeconds }} 秒</span>
      </p>
      <p v-if="item.evidencePathCompleteness === 'INCOMPLETE'" class="notice">
        仅展示当前可见的关联路径，影响范围可能不完整。
      </p>
      <details v-if="item.evidencePathJson?.length">
        <summary>事发时的直连关系 · {{ item.evidencePathJson.length }} 条</summary>
        <ol>
          <li v-for="(edge, i) in item.evidencePathJson" :key="i">
            <span
              >{{ devices.get(edge.upstreamSwitchId) ?? '上联设备' }} →
              {{ devices.get(edge.downstreamDeviceId) ?? '下联设备' }}</span
            >
            <span>{{ interval(edge.deltaSeconds) }}</span>
            <small v-if="edge.downstreamObservedAt"
              >下联异常 {{ formatTime(edge.downstreamObservedAt) }}</small
            >
            <small v-if="edge.rootObservedAt">上游异常 {{ formatTime(edge.rootObservedAt) }}</small>
          </li>
        </ol>
      </details>
      <p v-else class="notice">暂无可核查的上下游关系。</p>
      <p v-for="note in item.missingEvidence" :key="note" class="notice">{{ note }}</p>
      <details v-if="item.lateClues?.length" open>
        <summary>新线索 · {{ item.lateClues.length }} 条，尚未计入影响范围</summary>
        <ol>
          <li v-for="(clue, i) in item.lateClues" :key="i">
            <span>{{
              devices.get(clue.deviceId) ?? `待核查设备 ${clueNumbers.get(clue.deviceId)}`
            }}</span>
            <span>{{ formatTime(clue.observedAt) }}</span>
            <small>{{ clue.reason }}</small>
          </li>
        </ol>
      </details>
    </div>
    <p v-if="issue.detail?.rootCauseStatus === 'CONFIRMED'" class="decision">
      已确认根因 · {{ issue.detail.confirmedRootCauseText || '请查看处理记录' }}
    </p>
    <p v-else-if="issue.nativeStatus === 'REJECTED'" class="decision">主管已拒绝本次关联。</p>
    <p v-else class="decision">共同上游仅提供排查方向，根因尚未确认。</p>
  </section>
</template>
<style scoped>
.correlation {
  border: 1px solid var(--border);
  border-radius: var(--radius-panel);
  padding: 16px;
  background: linear-gradient(120deg, var(--surface-tint), var(--panel));
  overflow-wrap: anywhere;
}
.correlation h3 {
  margin: 0 0 10px;
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--accent-hover);
}
.candidate + .candidate {
  margin-top: 12px;
  border-top: 1px solid var(--border);
  padding-top: 12px;
}
.candidate details {
  margin: 8px 0;
}
.candidate summary {
  color: var(--accent);
  cursor: pointer;
  padding: 4px 0;
}
.candidate ol {
  margin: 4px 0;
  list-style: none;
  padding: 0;
  max-height: 280px;
  overflow: auto;
}
.candidate li {
  padding: 10px;
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 12px;
  background: var(--panel);
  border-bottom: 1px solid var(--border);
}
.candidate small {
  flex-basis: 100%;
  color: var(--text-muted);
}
.notice {
  color: var(--warning);
}
.decision {
  font-size: var(--type-list);
  color: var(--text-muted);
  margin-top: 8px;
}
</style>
