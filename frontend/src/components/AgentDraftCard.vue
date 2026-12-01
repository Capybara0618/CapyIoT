<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import AgentDraftReview from './AgentDraftReview.vue'
import { type AgentDraft, loadDraft, decideDraft, pendingDraftDecisions } from '../agentDrafts'
import { allowed } from '../video'
import { sessionVersion } from '../readContext'
const props = defineProps<{ draftId: string; compact?: boolean }>()
const emit = defineEmits<{
  updated: [draft: AgentDraft]
  busyChange: [value: boolean]
  dirtyChange: [value: boolean]
}>()
const draft = ref<AgentDraft | null>(null),
  error = ref(''),
  submitting = ref(false),
  now = ref(Date.now())
const decisionScope = sessionVersion() + ':' + props.draftId
const busy = computed(() => submitting.value || pendingDraftDecisions.has(decisionScope))
const canConfirm = computed(
  () => allowed('agent.draft.confirm').value && allowed('workorder.create').value,
)
watch(busy, (value) => emit('busyChange', value), { immediate: true })
const keys = new Map<string, string>()
const owner = Symbol('draft-card')
function settled(event: Event) {
  const detail = (event as CustomEvent<{ draftId: string; owner: symbol }>).detail
  if (detail?.draftId === props.draftId && detail.owner !== owner) void refresh()
}
window.addEventListener('capyiot:draft-decision-settled', settled)
let generation = 0,
  attempts = 0,
  poll: ReturnType<typeof setTimeout> | undefined,
  reading: AbortController | undefined
const clock = setInterval(() => {
  now.value = Date.now()
}, 1000)
async function refresh() {
  if (busy.value) return
  const current = ++generation
  reading?.abort()
  reading = new AbortController()
  try {
    const view = await loadDraft(props.draftId, reading.signal)
    if (current !== generation) return
    const changed =
      draft.value?.status !== view.status ||
      draft.value.execution?.status !== view.execution?.status
    draft.value = view
    error.value = ''
    if (changed) emit('updated', view)
    if (['CONFIRMED', 'EXECUTING'].includes(view.status) && attempts++ < 60) {
      clearTimeout(poll)
      poll = setTimeout(() => void refresh(), 2000)
    }
  } catch (e) {
    if (current === generation) {
      draft.value = null
      error.value = (e as Error).message
    }
  }
}
async function decide(action: 'confirm' | 'reject', reason?: string) {
  if (busy.value || !draft.value) return
  const session = sessionVersion()
  const reviewed = draft.value,
    key = reviewed.draftId + ':' + reviewed.revision + ':' + action,
    current = ++generation
  reading?.abort()
  clearTimeout(poll)
  submitting.value = true
  pendingDraftDecisions.add(decisionScope)
  error.value = ''
  if (!keys.has(key)) keys.set(key, crypto.randomUUID())
  try {
    const view = await decideDraft(reviewed, action, keys.get(key)!, reason)
    if (current === generation) {
      draft.value = view
      emit('updated', view)
    }
  } catch (e) {
    if (current === generation) {
      draft.value = null
      error.value = (e as Error).message
    }
  } finally {
    submitting.value = false
    pendingDraftDecisions.delete(decisionScope)
    attempts = 0
    // A focus/permission recheck can replace this card while the durable command finishes.
    // Let its replacement read the same draft receipt; never submit a second command.
    if (session === sessionVersion())
      window.dispatchEvent(
        new CustomEvent('capyiot:draft-decision-settled', {
          detail: { draftId: reviewed.draftId, owner },
        }),
      )
    if (current === generation && !error.value) void refresh()
  }
}
watch(
  () => props.draftId,
  () => {
    ++generation
    clearTimeout(poll)
    attempts = 0
    draft.value = null
    void refresh()
  },
  { immediate: true },
)
onBeforeUnmount(() => {
  window.removeEventListener('capyiot:draft-decision-settled', settled)
  ++generation
  emit('busyChange', false)
  emit('dirtyChange', false)
  reading?.abort()
  clearTimeout(poll)
  clearInterval(clock)
})
</script>
<template>
  <div class="agent-draft-card">
    <AgentDraftReview
      v-if="draft"
      :draft="draft"
      :busy="busy"
      :can-confirm="canConfirm"
      :now="now"
      :compact="compact"
      @dirty-change="emit('dirtyChange', $event)"
      @decide="decide"
    />
    <div v-else class="video-panel">
      <p v-if="error" class="video-error" role="alert">{{ error }}</p>
      <p v-else role="status">正在核查工单草稿…</p>
      <button :disabled="busy" @click="refresh">重新读取草稿</button>
    </div>
  </div>
</template>
