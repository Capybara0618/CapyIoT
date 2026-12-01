<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
defineProps<{ label: string; active?: boolean }>()
const emit = defineEmits<{ opened: [] }>()
const open = ref(false),
  root = ref<HTMLElement>(),
  trigger = ref<HTMLButtonElement>()
const id = useId()
function close(restoreFocus = false) {
  open.value = false
  if (restoreFocus) trigger.value?.focus()
}
async function toggle() {
  if (open.value) return close()
  emit('opened')
  open.value = true
  await nextTick()
  root.value
    ?.querySelector<HTMLElement>(
      '.queue-popover-panel button, .queue-popover-panel input, .queue-popover-panel select',
    )
    ?.focus()
}
function outside(event: PointerEvent) {
  if (!root.value?.contains(event.target as Node)) close()
}
function escape(event: KeyboardEvent) {
  if (open.value && event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    close(true)
  }
}
function focusOut() {
  void nextTick(() => {
    if (!root.value?.contains(document.activeElement)) close()
  })
}
onMounted(() => document.addEventListener('pointerdown', outside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', outside))
</script>
<template>
  <div ref="root" class="queue-popover" @keydown="escape" @focusout="focusOut">
    <button
      ref="trigger"
      type="button"
      class="queue-filter-button"
      :class="{ selected: active }"
      :aria-expanded="open"
      :aria-controls="id"
      @click="toggle"
    >
      <slot name="icon" /><span>{{ label }}</span
      ><ChevronDown :size="14" aria-hidden="true" />
    </button>
    <div v-if="open" :id="id" class="queue-popover-panel" role="dialog" :aria-label="label">
      <slot :close="() => close(true)" />
    </div>
  </div>
</template>
