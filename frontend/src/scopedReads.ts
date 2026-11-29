import { requestSnapshot, type ReadSnapshot, type RequestOptions } from './api'
import { authorizationKey, parkPath, requireIdentity } from './authorization'
import { abortedRead, onReadInvalidated, readVersion } from './readContext'
import { SharedReadPool } from './sharedReadPool'

const pool = new SharedReadPool()
onReadInvalidated(() => pool.clear())

/** Authenticated, deduplicated GET only; keys and values never enter browser storage. */
export async function scopedSnapshot<T>(
  path: string,
  init: RequestOptions = {},
): Promise<ReadSnapshot<T>> {
  if ((init.method ?? 'GET').toUpperCase() !== 'GET' || init.body)
    throw new Error('共享读取仅允许GET')
  if (/credential|secret|device-sessions|\/agent\//i.test(path))
    throw new Error('敏感数据和Agent不允许共享读取')
  await requireIdentity(init.signal ?? undefined)
  path = parkPath(path)
  const generation = readVersion()
  const headers = new Headers(init.headers)
  headers.set('X-CapyIoT-Legacy-View', 'false')
  const key = authorizationKey() + ':' + path + ':' + JSON.stringify([...headers.entries()])
  const result = await pool.read(
    key,
    (signal) => requestSnapshot<T>(path, { ...init, headers, signal }),
    init.signal ?? undefined,
  )
  if (generation !== readVersion()) throw abortedRead()
  return structuredClone(result)
}
