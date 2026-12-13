<script setup lang="ts">
import { deviceDisplayNames } from '../agentPresentation'
import { computed, ref, onBeforeUnmount, watch } from 'vue'
import {
  Copy,
  Check,
  ChevronRight,
  BookOpen,
  Monitor,
  CircleAlert,
  ClipboardList,
  ArrowUpRight,
  RotateCcw,
} from 'lucide-vue-next'
import type { AgentRun } from '../agentChat'
import { answerObjects, visibleAnswer, objectAliases, objectTextParts } from '../agentPresentation'
import AgentMarkdown from './AgentMarkdown'
const props = defineProps<{
  run: AgentRun
  selected?: string
  regenerate?: boolean
  busy?: boolean
}>()
const emit = defineEmits<{ evidence: [id?: string]; regenerate: [] }>()
let reset: ReturnType<typeof setTimeout> | undefined
onBeforeUnmount(() => clearTimeout(reset))
const copied = ref(false),
  copyError = ref('')
// The saved answer describes the draft at proposal time. The current execution receipt takes precedence.
const historicalAdvice = computed(
  () =>
    Boolean(props.run.draftId) &&
    (props.run.executionStatus !== 'NOT_EXECUTED' || props.run.status !== 'WAITING_CONFIRMATION'),
)
const adviceTitle = computed(() => (historicalAdvice.value ? '拟单时的建议' : '建议操作'))
const answer = computed(() =>
  props.run.contentStatus === 'VISIBLE'
    ? visibleAnswer(props.run.answer, props.run.evidenceReferences)
    : null,
)
const expandedFacts = ref(false)
watch(
  () => [props.run.runId, props.run.contentStatus] as const,
  () => {
    expandedFacts.value = false
  },
)
const folded = computed(() => (answer.value?.facts.length ?? 0) > 4)
const sections = computed(() =>
  answer.value
    ? [
        { title: '已核查事实', claims: answer.value.facts, facts: true },
        { title: '分析与推断', claims: answer.value.inferences, facts: false },
      ]
    : [],
)
const evidenceNumber = (id: string) =>
  props.run.evidenceReferences.findIndex((item) => item.evidenceId === id) + 1
const aliases = computed(() => objectAliases(answer.value ? props.run.evidenceReferences : []))
const displayNames = computed(() =>
  deviceDisplayNames(answer.value ? props.run.evidenceReferences : []),
)
const cardLabel = (label: string) =>
  (label.startsWith('设备 ') ? displayNames.value.get(label.slice(3)) : undefined) ??
  objectTextParts(label, aliases.value)
    .map((part) => aliases.value.get(part) ?? part)
    .join('')
const objects = computed(() =>
  answer.value
    ? answerObjects(answer.value, props.run.evidenceReferences)
    : { items: [], ordered: false },
)
async function copy() {
  if (!answer.value) return
  const value = answer.value
  try {
    await navigator.clipboard.writeText(
      [
        ...sections.value
          .filter((s) => s.claims.length)
          .map(
            (s) =>
              s.title +
              '\n' +
              s.claims
                .map(
                  (c) =>
                    c.statement +
                    ' ' +
                    c.evidenceIds.map((id) => '[' + evidenceNumber(id) + ']').join(''),
                )
                .join('\n'),
          ),
        value.recommendations.length
          ? adviceTitle.value + '\n' + value.recommendations.join('\n')
          : '',
        value.unknowns.length ? '仍需核查\n' + value.unknowns.join('\n') : '',
        ...props.run.evidenceReferences.map(
          (source, index) =>
            '[' + (index + 1) + '] ' + source.summary + ' · 查询于 ' + source.retrievedAt,
        ),
      ]
        .filter(Boolean)
        .join('\n\n'),
    )
    copied.value = true
    clearTimeout(reset)
    reset = setTimeout(() => {
      copied.value = false
    }, 2000)
    copyError.value = ''
  } catch {
    copied.value = false
    copyError.value = '复制未完成，请选择文字复制。'
  }
}
</script>
<template>
  <div v-if="run.contentStatus === 'NO_EVIDENCE'" class="video-notice" role="status">
    本次没有取得可复核的证据，暂时无法给出结论。请补充设备编号、故障号或工单号，并注明要查询的时间段。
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
    <section
      v-for="section in sections.filter((item) => item.claims.length)"
      :key="section.title"
      :class="{ 'agent-assessment': !section.facts }"
    >
      <h3>{{ section.title }}</h3>
      <ul>
        <li
          v-for="(claim, index) in section.facts && folded && !expandedFacts
            ? section.claims.slice(0, 2)
            : section.claims"
          :key="index"
        >
          <AgentMarkdown :text="claim.statement" :aliases="aliases" /><button
            v-for="id in claim.evidenceIds"
            :key="id"
            class="agent-citation"
            :aria-pressed="selected === id"
            :title="run.evidenceReferences[evidenceNumber(id) - 1]?.summary"
            :aria-label="'查看证据 ' + evidenceNumber(id)"
            @click="emit('evidence', id)"
          >
            [{{ evidenceNumber(id) }}]
          </button>
        </li>
      </ul>
      <button
        v-if="section.facts && folded"
        type="button"
        class="agent-more-facts"
        :aria-expanded="expandedFacts"
        @click="expandedFacts = !expandedFacts"
      >
        {{
          expandedFacts ? '收起核查记录' : '展开其余 ' + (section.claims.length - 2) + ' 条核查记录'
        }}
        <ChevronRight :size="14" aria-hidden="true" />
      </button>
    </section>
    <section v-if="answer.recommendations.length" class="agent-next-steps">
      <component :is="historicalAdvice ? 'details' : 'div'">
        <summary v-if="historicalAdvice" class="agent-prior-advice">查看{{ adviceTitle }}</summary>
        <h3 v-else>{{ adviceTitle }}</h3>
        <ol>
          <li v-for="(item, index) in answer.recommendations" :key="index">
            <AgentMarkdown :text="item" :aliases="aliases" />
          </li>
        </ol>
      </component>
    </section>
    <section v-if="answer.unknowns.length" class="agent-unknowns">
      <h3>仍需核查</h3>
      <ul>
        <li v-for="(item, index) in answer.unknowns" :key="index">
          <AgentMarkdown :text="item" :aliases="aliases" />
        </li>
      </ul>
    </section>
    <nav v-if="objects.items.length" aria-label="关联业务对象" class="agent-objects">
      <small v-if="!objects.ordered" class="video-muted">查询涉及</small>
      <RouterLink
        v-for="item in objects.items.slice(0, 6)"
        :key="item.label"
        :title="item.label"
        :to="{ path: item.path, query: item.query }"
      >
        <component
          :is="
            item.path === '/devices'
              ? Monitor
              : item.path === '/alarms'
                ? CircleAlert
                : ClipboardList
          "
          :size="15"
          aria-hidden="true"
        />
        <span>{{ cardLabel(item.label) }}</span><ArrowUpRight :size="13" aria-hidden="true" />
      </RouterLink>
      <button v-if="objects.items.length > 6" class="link" @click="emit('evidence')">
        更多关联对象
      </button>
    </nav>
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
      <button
        v-if="regenerate"
        class="agent-copy-button"
        :disabled="busy"
        @click="emit('regenerate')"
      >
        <RotateCcw :size="14" />重新生成
      </button>
    </div>
    <p v-if="copyError" role="status" class="video-muted">{{ copyError }}</p>
  </div>
  <p v-else-if="run.answer" class="video-notice">
    回答或引用格式不完整，暂不展示。请刷新运行状态核查。
  </p>
</template>
