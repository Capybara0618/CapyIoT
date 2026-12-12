<script setup lang="ts">
import { computed, ref } from 'vue'
import { Copy, Check, ChevronRight, BookOpen } from 'lucide-vue-next'
import type { AgentRun } from '../agentChat'
import { visibleAnswer } from '../agentPresentation'
const props = defineProps<{ run: AgentRun }>()
const emit = defineEmits<{ evidence: [id?: string] }>()
const copied = ref(false),
  copyError = ref('')
const answer = computed(() =>
  props.run.contentStatus === 'VISIBLE'
    ? visibleAnswer(props.run.answer, props.run.evidenceReferences)
    : null,
)
const sections = computed(() =>
  answer.value
    ? [
        { title: '已核查事实', claims: answer.value.facts },
        { title: '分析与推断', claims: answer.value.inferences },
      ]
    : [],
)
const evidenceNumber = (id: string) =>
  props.run.evidenceReferences.findIndex((item) => item.evidenceId === id) + 1
async function copy() {
  if (!answer.value) return
  const value = answer.value
  try {
    await navigator.clipboard.writeText(
      [
        ...sections.value
          .filter((s) => s.claims.length)
          .map((s) => s.title + '\n' + s.claims.map((c) => c.statement).join('\n')),
        value.recommendations.length ? '建议操作\n' + value.recommendations.join('\n') : '',
        value.unknowns.length ? '仍需核查\n' + value.unknowns.join('\n') : '',
      ]
        .filter(Boolean)
        .join('\n\n'),
    )
    copied.value = true
    copyError.value = ''
  } catch {
    copyError.value = '复制未完成，请选择文字复制。'
  }
}
</script>
<template>
  <div v-if="run.contentStatus === 'NO_EVIDENCE'" class="video-notice" role="status">
    本次没有取得可复核的证据，暂时无法给出结论。请核对查询对象和时间范围后重试。
  </div>
  <div v-else-if="run.contentStatus === 'RECHECK_UNAVAILABLE'" class="video-notice" role="status">
    暂时无法复核来源，回答和引用已隐藏。请稍后刷新对话。
  </div>
  <div v-else-if="run.contentStatus === 'RECHECKING'" class="video-notice" role="status">
    正在重新核查来源，原内容已隐藏。
  </div>
  <div v-else-if="run.contentStatus !== 'VISIBLE'" class="video-notice" role="status">
    当前权限或可见数据已变化，这条历史回答与引用已隐藏。可在当前授权范围内重新提问。
  </div>
  <div v-else-if="answer" class="agent-answer">
    <section v-for="section in sections.filter((item) => item.claims.length)" :key="section.title">
      <h3>{{ section.title }}</h3>
      <ul>
        <li v-for="(claim, index) in section.claims" :key="index">
          <span>{{ claim.statement }}</span><button
            v-for="id in claim.evidenceIds"
            :key="id"
            class="agent-citation"
            :aria-label="'查看证据 ' + evidenceNumber(id)"
            @click="emit('evidence', id)"
          >
            [{{ evidenceNumber(id) }}]
          </button>
        </li>
      </ul>
    </section>
    <section v-if="answer.recommendations.length">
      <h3>建议操作</h3>
      <ul>
        <li v-for="(item, index) in answer.recommendations" :key="index">{{ item }}</li>
      </ul>
    </section>
    <section v-if="answer.unknowns.length" class="agent-unknowns">
      <h3>仍需核查</h3>
      <ul>
        <li v-for="(item, index) in answer.unknowns" :key="index">{{ item }}</li>
      </ul>
    </section>
    <div class="agent-answer-tools">
      <button
        v-if="run.evidenceReferences.length"
        class="agent-source-button"
        @click="emit('evidence')"
      >
        <BookOpen :size="15" />来源证据 · {{ run.evidenceReferences.length
        }}<ChevronRight :size="14" />
      </button>
      <button
        class="agent-copy-button"
        :aria-label="copied ? '已复制回答' : '复制回答'"
        @click="copy"
      >
        <Check v-if="copied" :size="14" /><Copy v-else :size="14" />{{ copied ? '已复制' : '复制' }}
      </button>
    </div>
    <p v-if="copyError" role="status" class="video-muted">{{ copyError }}</p>
  </div>
  <p v-else-if="run.answer" class="video-notice">
    回答或引用格式不完整，暂不展示。请刷新运行状态核查。
  </p>
</template>
