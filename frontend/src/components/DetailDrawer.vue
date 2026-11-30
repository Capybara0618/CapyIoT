<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch, useId } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
const props = withDefaults(
  defineProps<{ title: string; dirty?: boolean; wide?: boolean; busy?: boolean }>(),
  {
    dirty: false,
    wide: false,
    busy: false,
  },
)
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement | null>(null),
  leaving = ref(false)
const titleId = useId()
let decideNavigation: ((leave: boolean) => void) | null = null
let origin: HTMLElement | null = null
let startedOnBackdrop = false
function outside(event: MouseEvent | PointerEvent) {
  const el = dialog.value
  if (!el || event.target !== el) return false
  const bounds = el.getBoundingClientRect()
  return (
    event.clientX < bounds.left ||
    event.clientX >= bounds.right ||
    event.clientY < bounds.top ||
    event.clientY >= bounds.bottom
  )
}
function backdropClick(event: MouseEvent) {
  const shouldClose = startedOnBackdrop && outside(event)
  startedOnBackdrop = false
  if (shouldClose) close()
}
function close() {
  if (props.busy) return
  if (props.dirty) leaving.value = true
  else emit('close')
}
function keepFocus(event: KeyboardEvent) {
  if (event.key !== 'Tab' || !dialog.value) return
  const nodes = Array.from(
    dialog.value.querySelectorAll<HTMLElement>(
      'a[href],button,input,select,textarea,summary,[tabindex]',
    ),
  ).filter(
    (el) => el.tabIndex >= 0 && !el.hasAttribute('disabled') && el.getClientRects().length > 0,
  )
  const first = nodes[0],
    last = nodes.at(-1)
  if (!first || !last) {
    event.preventDefault()
    dialog.value.focus()
    return
  }
  if (
    !dialog.value.contains(document.activeElement) ||
    (!event.shiftKey && document.activeElement === last)
  ) {
    event.preventDefault()
    first.focus()
  } else if (event.shiftKey && document.activeElement === first) {
    event.preventDefault()
    last.focus()
  }
}
onMounted(() => {
  origin = document.activeElement as HTMLElement
  dialog.value?.showModal()
})
onBeforeUnmount(() => {
  decideNavigation?.(false)
  dialog.value?.close()
  origin?.focus()
})
onBeforeRouteLeave(() => {
  if (props.busy) return false
  if (!props.dirty) return true
  leaving.value = true
  return new Promise<boolean>((resolve) => {
    decideNavigation = resolve
  })
})
function continueEditing() {
  leaving.value = false
  decideNavigation?.(false)
  decideNavigation = null
}
function discard() {
  if (props.busy) return
  if (decideNavigation) {
    decideNavigation(true)
    decideNavigation = null
  } else emit('close')
}
watch(
  () => props.dirty,
  (value) => {
    if (!value) leaving.value = false
  },
)
</script>
<template>
  <Teleport to="body">
    <dialog
      ref="dialog"
      class="detail-drawer video-page"
      :class="{ wide }"
      :aria-labelledby="titleId"
      @cancel.prevent="close"
      @keydown="keepFocus"
      @pointerdown="startedOnBackdrop = $event.button === 0 && outside($event)"
      @pointercancel="startedOnBackdrop = false"
      @click="backdropClick"
    >
      <header>
        <div class="drawer-heading">
          <h2 :id="titleId">{{ title }}</h2>
          <button
            class="drawer-close-button"
            type="button"
            aria-label="关闭详情"
            :disabled="busy"
            @click="close"
          >
            关闭
          </button>
        </div>
        <div v-if="leaving" class="video-notice drawer-leave-notice" role="alert">
          还有未保存的内容。<button type="button" @click="continueEditing">继续编辑</button
          ><button type="button" :disabled="busy" @click="discard">放弃并关闭</button>
        </div>
      </header>
      <slot />
    </dialog>
  </Teleport>
</template>
<style scoped>
.detail-drawer > header {
  display: block;
}
.drawer-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
}
.drawer-heading h2 {
  min-width: 0;
  margin: 0;
  overflow-wrap: anywhere;
}
.drawer-close-button {
  flex-shrink: 0;
  white-space: nowrap;
}
.drawer-leave-notice {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 16px 0 0;
}
</style>
