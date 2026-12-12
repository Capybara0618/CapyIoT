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
    if (!view.value?.clientHeight || paused.value) return
    following.value = view.value.scrollHeight - view.value.scrollTop - view.value.clientHeight < 48
  }
  function bottom() {
    following.value = true
    if (view.value) view.value.scrollTop = view.value.scrollHeight
  }
  // A long verified answer should open at its beginning, leaving its sources below.
  function revealAnswer() {
    const viewport = view.value
    if (!viewport?.clientHeight || !following.value || paused.value) return
    const answer = content.value?.querySelector<HTMLElement>(
      '.agent-turn:last-of-type .agent-answer',
    )
    if (!answer || answer.offsetHeight <= viewport.clientHeight) return
    following.value = false
    viewport.scrollTop +=
      answer.getBoundingClientRect().top - viewport.getBoundingClientRect().top - 20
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
    if (view.value) observer.observe(view.value)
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
  return { following, scroll, bottom, reset, revealAnswer }
}
