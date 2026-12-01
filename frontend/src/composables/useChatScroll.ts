import { nextTick, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'

/** Follow arriving content only while the reader stays at the end of the conversation. */
export function useChatScroll(
  view: Ref<HTMLElement | null>,
  content: Ref<HTMLElement | null>,
  paused: Ref<boolean>,
) {
  const following = ref(true)
  let observer: ResizeObserver | undefined,
    frame = 0
  function scroll() {
    if (!view.value || paused.value) return
    following.value = view.value.scrollHeight - view.value.scrollTop - view.value.clientHeight < 80
  }
  function bottom() {
    following.value = true
    if (view.value) view.value.scrollTop = view.value.scrollHeight
  }
  function resized() {
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(() => {
      if (following.value && !paused.value) bottom()
    })
  }
  onMounted(() => {
    observer = new ResizeObserver(resized)
    if (content.value) observer.observe(content.value)
  })
  watch(content, (element, previous) => {
    if (previous) observer?.unobserve(previous)
    if (element) observer?.observe(element)
  })
  async function reset() {
    following.value = true
    await nextTick()
    bottom()
  }
  onBeforeUnmount(() => {
    observer?.disconnect()
    cancelAnimationFrame(frame)
  })
  return { following, scroll, bottom, reset }
}
