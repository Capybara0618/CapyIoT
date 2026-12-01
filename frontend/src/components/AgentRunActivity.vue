<script setup lang="ts">
import { computed } from 'vue'
import { CheckCircle2, ChevronDown, LoaderCircle, CircleAlert } from 'lucide-vue-next'
import { activeRun, runStatus, type AgentRun } from '../agentChat'
import type { AgentProgress } from '../useAgentChat'
const props = defineProps<{ run: AgentRun; steps: AgentProgress[]; phase?: string }>()
const running = computed(() => activeRun(props.run.status))
const successful = computed(() => ['SUCCEEDED', 'WAITING_CONFIRMATION'].includes(props.run.status))
const count = computed(() => Math.max(props.run.toolCallCount, props.steps.length))
const text = computed(() =>
  running.value ? props.phase || '正在核对查询状态' : runStatus(props.run.status),
)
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
      <li v-for="step in steps" :key="step.callId">
        <span>{{ step.label }}</span><span
          :class="{ unfinished: !['SUCCEEDED', 'EMPTY'].includes(step.status) }"
          >{{
            step.status === 'STARTED'
              ? running
                ? '进行中'
                : '未取得完成回执'
              : ['SUCCEEDED', 'EMPTY'].includes(step.status)
                ? '已完成'
                : '未完成'
          }}</span
        >
      </li>
    </ol>
    <p v-else>
      {{ running ? '正在读取已保存的查询状态。' : '本次历史记录仅提供调用总数，未保存逐步明细。' }}
    </p>
  </details>
</template>
