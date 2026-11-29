/** Display-only redaction; never use raw technical payloads as executable HTML. */
export function redactedPayload(value: unknown, depth = 0): unknown {
  if (depth > 12) return '[内容层级过深]'
  if (Array.isArray(value)) return value.slice(0, 100).map((v) => redactedPayload(v, depth + 1))
  if (value && typeof value === 'object')
    return Object.fromEntries(
      Object.entries(value).map(([key, v]) => [
        key,
        /secret|password|token|authorization|credential|private.?key/i.test(key)
          ? '[已隐藏]'
          : redactedPayload(v, depth + 1),
      ]),
    )
  return typeof value === 'string' ? value.slice(0, 4000) : value
}
