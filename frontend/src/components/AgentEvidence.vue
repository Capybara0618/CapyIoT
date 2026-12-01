<script setup lang="ts">
import { nextTick, watch } from 'vue'
import type { AgentRun } from '../agentChat'
import { evidenceLinks } from '../agentPresentation'
import { formatTime } from '../domain'
import { label } from '../video'
import { ExternalLink } from 'lucide-vue-next'
const props = defineProps<{ run: AgentRun; selectedId?: string }>()
watch(
  () => props.selectedId,
  async (id) => {
    await nextTick()
    if (id)
      document
        .getElementById('agent-evidence-' + props.run.runId + '-' + id)
        ?.scrollIntoView({ block: 'nearest' })
  },
  { immediate: true },
)
</script>
<template>
  <div v-if="run.contentStatus === 'VISIBLE'" class="agent-evidence-list">
    <p v-if="!run.evidenceReferences.length" class="agent-side-empty">
      本次回答没有可展示的来源证据。
    </p>
    <article
      v-for="(evidence, index) in run.evidenceReferences"
      :id="'agent-evidence-' + run.runId + '-' + evidence.evidenceId"
      :key="evidence.evidenceId"
      :class="{ selected: selectedId === evidence.evidenceId }"
    >
      <header>
        <span class="agent-evidence-number">{{ index + 1 }}</span><span>{{
          label(evidence.freshnessStatus)
        }}</span>
      </header>
      <p>{{ evidence.summary }}</p>
      <time>{{ formatTime(evidence.retrievedAt) }}</time>
      <p v-if="evidence.completeness === 'INCOMPLETE'" class="agent-evidence-incomplete">
        此来源仅包含部分记录。
      </p>
      <div class="agent-evidence-links">
        <RouterLink
          v-for="(link, i) in evidenceLinks(evidence)"
          :key="link.path + JSON.stringify(link.query)"
          :to="{ path: link.path, query: link.query }"
          >{{
            link.path === '/topology'
              ? '查看关联拓扑'
              : link.path === '/devices'
                ? '查看设备'
                : link.path === '/alarms'
                  ? '查看异常'
                  : '查看工单'
          }}<span
            v-if="evidenceLinks(evidence).filter((item) => item.path === link.path).length > 1"
          >
            {{ i + 1 }}</span
          ><ExternalLink :size="12" aria-hidden="true"
        /></RouterLink>
      </div>
    </article>
  </div>
  <p v-else class="agent-side-empty">当前证据正在重新核查或已不再可见。</p>
</template>
