import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

/** Only non-sensitive filters and record IDs belong in the URL. */
export function usePageQuery() {
  const route = useRoute(),
    router = useRouter()
  const value = (key: string, fallback = '') =>
    computed(() => (typeof route.query[key] === 'string' ? (route.query[key] as string) : fallback))
  const page = computed(() => Math.max(1, Number.parseInt(String(route.query.page ?? '1')) || 1))
  const update = (values: Record<string, string | number | null | undefined>) =>
    router.replace({
      query: {
        ...route.query,
        ...Object.fromEntries(
          Object.entries(values).map(([key, v]) => [
            key,
            v === '' || v == null ? undefined : String(v),
          ]),
        ),
      },
    })
  return { value, page, update }
}
