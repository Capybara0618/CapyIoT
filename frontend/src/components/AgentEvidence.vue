<script setup lang="ts">
import { computed, nextTick, watch } from 'vue'
import { toolLabels, type AgentRun } from '../agentChat'
import { deviceDisplayNames, evidenceLinks, observationText } from '../agentPresentation'
import { formatTime } from '../domain'
import { ExternalLink } from 'lucide-vue-next'
const props = defineProps<{ run: AgentRun; selectedId?: string }>()
const names = computed(() =>
  deviceDisplayNames(props.run.contentStatus === 'VISIBLE' ? props.run.evidenceReferences : []),
)
const sources = computed(() =>
  props.run.contentStatus === 'VISIBLE'
    ? props.run.evidenceReferences.map((evidence) => ({
        ...evidence,
        links: evidenceLinks(evidence),
        readings: (evidence.observations ?? [])
          .slice(0, 48)
          .map((item) => ({
            ...item,
            text: observationText(item.kind, item.value),
          }))
          .filter((item) => item.text),
      }))
    : [],
)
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
      v-for="(evidence, index) in sources"
      :id="'agent-evidence-' + run.runId + '-' + evidence.evidenceId"
      :key="evidence.evidenceId"
      :class="{ selected: selectedId === evidence.evidenceId }"
      :aria-current="selectedId === evidence.evidenceId ? 'true' : undefined"
    >
      <header>
        <span class="agent-evidence-number">{{ index + 1 }}</span>
        <strong>{{ toolLabels[evidence.toolName] ?? '业务查询' }}</strong>
        <span v-if="evidence.freshnessStatus === 'FRESH'">查询时有效</span>
        <span v-else-if="evidence.freshnessStatus === 'INSUFFICIENT'">查询时数据缺失或已过期</span>
      </header>
      <p>{{ evidence.summary }}</p>
      <time v-if="evidence.observedAt" :datetime="evidence.observedAt">
        摄像机采样于 {{ formatTime(evidence.observedAt) }}
      </time>
      <time :datetime="evidence.retrievedAt">查询于 {{ formatTime(evidence.retrievedAt) }}</time>
      <div v-if="evidence.readings.length" class="agent-readings">
        <div v-for="(item, i) in evidence.readings.slice(0, 4)" :key="i">
          <strong>{{ names.get(item.subjectId) ?? item.subjectId }}</strong><span>{{
            item.text
          }}</span>
          <time
            v-if="item.at && item.at !== evidence.observedAt && item.at !== evidence.retrievedAt"
            :datetime="item.at"
            >{{ formatTime(item.at) }}</time
          >
        </div>
        <details v-if="evidence.readings.length > 4" :open="selectedId === evidence.evidenceId">
          <summary>另有 {{ evidence.readings.length - 4 }} 条核查记录</summary>
          <div v-for="(item, i) in evidence.readings.slice(4)" :key="i">
            <strong>{{ names.get(item.subjectId) ?? item.subjectId }}</strong><span>{{
              item.text
            }}</span>
            <time :datetime="item.at">{{ formatTime(item.at) }}</time>
          </div>
        </details>
      </div>
      <p
        v-if="evidence.truncated || evidence.observationsTruncated"
        class="agent-evidence-incomplete"
      >
        仅显示部分记录，请缩小查询范围。
      </p>
      <p v-else-if="evidence.completeness === 'INCOMPLETE'" class="agent-evidence-incomplete">
        部分记录或字段缺失，请查看关联对象。
      </p>
      <p v-else-if="evidence.completeness !== 'COMPLETE'" class="agent-evidence-incomplete">
        此次查询的完整性未知。
      </p>
      <div class="agent-evidence-links">
        <RouterLink
          v-for="link in evidence.links"
          :key="link.path + JSON.stringify(link.query)"
          :to="{ path: link.path, query: link.query }"
          :title="link.label"
          >{{
            link.path === '/topology'
              ? '查看关联拓扑'
              : link.path === '/devices'
                ? '查看设备'
                : link.path === '/alarms'
                  ? '查看异常'
                  : '查看工单'
          }}<span v-if="evidence.links.filter((item) => item.path === link.path).length > 1">
            {{ link.label }}</span
          ><ExternalLink :size="12" aria-hidden="true"
        /></RouterLink>
      </div>
    </article>
  </div>
  <p v-else class="agent-side-empty">当前证据正在重新核查或已不再可见。</p>
</template>

<style scoped>
.agent-evidence-list header {
  flex-wrap: wrap;
}
.agent-evidence-list strong {
  color: var(--text);
}
</style>
