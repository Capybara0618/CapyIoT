<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch, useId } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
const props = withDefaults(defineProps<{ title: string; dirty?: boolean; wide?: boolean }>(), {
  dirty: false,
  wide: false,
})
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement | null>(null),
  leaving = ref(false)
const titleId = useId()
let decideNavigation: ((leave: boolean) => void) | null = null
let origin: HTMLElement | null = null
function close() {
  if (props.dirty) leaving.value = true
  else emit('close')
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
    >
      <header>
        <h2 :id="titleId">{{ title }}</h2>
        <button type="button" aria-label="关闭详情" @click="close">关闭</button>
      </header>
      <div v-if="leaving" class="video-notice" role="alert">
        还有未保存的内容。<button type="button" @click="continueEditing">继续编辑</button
        ><button type="button" @click="discard">放弃并关闭</button>
      </div>
      <slot />
    </dialog>
  </Teleport>
</template>
