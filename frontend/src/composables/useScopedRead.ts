import { computed, onScopeDispose, shallowRef, ref } from 'vue'
import type { ReadSnapshot } from '../api'
import { isReadAbort, onReadInvalidated } from '../readContext'

export function useScopedRead<T>(load: (signal: AbortSignal) => Promise<ReadSnapshot<T>>, empty: (value: T) => boolean = () => false) {
  const snapshot = shallowRef<ReadSnapshot<T> | null>(null)
  const error = shallowRef<Error | null>(null)
  const loading = ref(false)
  let generation = 0
  let reading: AbortController | null = null
  const status = computed(() => loading.value ? (snapshot.value ? 'refreshing' : 'loading')
    : error.value ? (snapshot.value ? 'stale' : 'error')
      : snapshot.value ? (snapshot.value.meta.stale ? 'stale' : empty(snapshot.value.data) ? 'empty' : 'ready') : 'idle')
  const data = computed(() => snapshot.value?.data ?? null)
  function clear() {
    ++generation
    reading?.abort()
    snapshot.value = null
    loading.value = false
    error.value = null
  }
  async function refresh(reset = false) {
    const current = ++generation
    reading?.abort()
    reading = new AbortController()
    if (reset) snapshot.value = null
    loading.value = true
    error.value = null
    try {
      const result = await load(reading.signal)
      if (current === generation) snapshot.value = result
    } catch (cause) {
      if (current === generation && !isReadAbort(cause)) error.value = cause as Error
    } finally {
      if (current === generation) loading.value = false
    }
  }
  const unsubscribe = onReadInvalidated(reason => {
    if (reason === 'write') { if (snapshot.value) snapshot.value = { ...snapshot.value, meta: { ...snapshot.value.meta, stale: true } }; return }
    clear()
  })
  onScopeDispose(() => { clear(); unsubscribe() })
  return { data, snapshot, loading, error, status, refresh, clear }
}
