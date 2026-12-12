<script setup lang="ts">
import { computed } from 'vue'
import { CheckCircle2, ChevronDown, LoaderCircle, CircleAlert } from 'lucide-vue-next'
import { activeRun, runStatus, type AgentRun } from '../agentChat'
import type { AgentProgress } from '../useAgentChat'
const props = defineProps<{ run: AgentRun; steps: AgentProgress[]; phase?: string }>()
const emit = defineEmits<{ evidence: [id: string] }>()
const results = computed(() =>
  props.steps.map((step) => ({
    ...step,
    source: props.run.evidenceReferences.find((item) => item.sourceId === step.callId),
  })),
)
function statusLabel(value: string) {
  switch (value) {
    case 'STARTED':
      return running.value ? '进行中' : '未取得完成回执'
    case 'SUCCEEDED':
      return '已完成'
    case 'EMPTY':
      return '未匹配记录'
    case 'REJECTED':
      return '未获受理'
    case 'TIMED_OUT':
      return '查询超时'
    default:
      return '未完成'
  }
}
const running = computed(() => activeRun(props.run.status))
const successful = computed(() => ['SUCCEEDED', 'WAITING_CONFIRMATION'].includes(props.run.status))
const count = computed(() => Math.max(props.run.toolCallCount, props.steps.length))
const text = computed(() => {
  const run = props.run
  if (running.value) return props.phase || '正在核对查询状态'
  // The draft is persisted independently, before the model returns its final answer.
  if (run.draftId && !run.answer) {
    if (run.status === 'TIMED_OUT') return '草稿已保存，回答生成超时'
    if (run.status === 'FAILED')
      return run.errorCode === 'MODEL_INVALID_OUTPUT'
        ? '草稿已保存，未能生成有效总结'
        : '草稿已保存，后续处理未完成'
  }
  return runStatus(run.status)
})
</script>
<template>
  <details
    v-if="run.contentStatus === 'VISIBLE'"
    class="agent-activity"
    :class="{ running, successful }"
  >
    <summary>
      <LoaderCircle v-if="running" :size="16" class="spinning" aria-hidden="true" />
      <CheckCircle2 v-else-if="successful" :size="16" aria-hidden="true" />
      <CircleAlert v-else :size="16" aria-hidden="true" />
      <span :role="running ? 'status' : undefined">{{ text }}</span>
      <span v-if="count" class="agent-activity-count">{{ count }} 次工具调用</span>
      <ChevronDown :size="14" class="agent-disclosure-chevron" aria-hidden="true" />
    </summary>
    <ol v-if="steps.length">
      <li v-for="step in results" :key="step.callId">
        <span>{{ step.label }}</span>
        <small v-if="step.durationMs !== undefined">{{ step.durationMs }} ms</small>
        <button v-if="step.source" class="link" @click="emit('evidence', step.source.evidenceId)">
          核对来源
        </button>
        <small v-else-if="step.evidenceCount">{{ step.evidenceCount }} 条证据</small>
        <span :class="{ unfinished: !['SUCCEEDED', 'EMPTY'].includes(step.status) }">{{
          statusLabel(step.status)
        }}</span>
      </li>
    </ol>
    <ol v-else-if="!running && run.evidenceReferences.length">
      <li v-for="(source, index) in run.evidenceReferences" :key="source.evidenceId">
        <button class="link" @click="emit('evidence', source.evidenceId)">
          来源 {{ index + 1 }} · {{ source.summary }}
        </button>
      </li>
    </ol>
    <p v-else>
      {{ running ? '正在读取已保存的查询状态。' : '本次历史记录仅提供调用总数，未保存逐步明细。' }}
    </p>
  </details>
</template>
