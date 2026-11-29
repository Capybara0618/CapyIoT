<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
const props = withDefaults(defineProps<{ title: string; dirty?: boolean; wide?: boolean }>(), { dirty: false, wide: false })
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement | null>(null), leaving = ref(false)
let origin: HTMLElement | null = null
function close() { if (props.dirty) leaving.value = true; else emit('close') }
onMounted(() => { origin = document.activeElement as HTMLElement; dialog.value?.showModal() })
onBeforeUnmount(() => { dialog.value?.close(); origin?.focus() })
watch(() => props.dirty, value => { if (!value) leaving.value = false })
</script>
<template>
  <Teleport to="body">
    <dialog ref="dialog" class="detail-drawer video-page" :class="{ wide }" aria-labelledby="drawer-title" @cancel.prevent="close">
      <header><h2 id="drawer-title">{{ title }}</h2><button type="button" aria-label="关闭详情" @click="close">关闭</button></header>
      <div v-if="leaving" class="video-notice" role="alert">还有未保存的内容。<button type="button" @click="leaving = false">继续编辑</button><button type="button" @click="emit('close')">放弃并关闭</button></div>
      <slot />
    </dialog>
  </Teleport>
</template>
