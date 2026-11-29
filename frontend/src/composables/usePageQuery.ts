import { computed } from 'vue'
import { useRoute, useRouter, type LocationQueryRaw } from 'vue-router'

/** Only non-sensitive filters and record IDs belong in the URL. */
export function usePageQuery() {
  const route = useRoute(),
    router = useRouter()
  const value = (key: string, fallback = '') =>
    computed(() => (typeof route.query[key] === 'string' ? (route.query[key] as string) : fallback))
  const page = computed(() => Math.max(1, Number.parseInt(String(route.query.page ?? '1')) || 1))
  let requested: LocationQueryRaw | null = null
  let requestedPath = ''
  let revision = 0
  const update = async (values: Record<string, string | number | null | undefined>) => {
    const current = ++revision
    if (requestedPath !== route.path) requested = null
    requestedPath = route.path
    const query = {
      // A following list refresh must retain an ID whose navigation is still pending.
      ...(requested ?? route.query),
      ...Object.fromEntries(
        Object.entries(values).map(([key, v]) => [
          key,
          v === '' || v == null ? undefined : String(v),
        ]),
      ),
    }
    requested = query
    try {
      return await router.replace({ path: requestedPath, query })
    } finally {
      if (current === revision) requested = null
    }
  }
  return { value, page, update }
}
