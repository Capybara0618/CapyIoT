import { assertSession, invalidateReads, sessionVersion } from './readContext'

export interface ApiResponse<T> {
  code: string
  message: string
  data: T
  traceId: string
  details?: Record<string, unknown>
}

export interface UserInfo {
  userId: string
  loginName: string
  displayName: string
  authorizationVersion: number
  roleCodes: (
    'SYS_ADMIN' | 'OPS_SUPERVISOR' | 'OPS_OPERATOR' | 'REPAIR_TECH' | 'ACCEPTANCE_STAFF'
  )[]
}

export interface LoginResult {
  accessToken: string
  tokenType: 'Bearer'
  expiresAt: string
  user: UserInfo
}

export interface Health {
  service: string
  status: 'UP'
  checkedAt: string
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code = '',
    public details: Record<string, unknown> = {},
  ) {
    super(message)
  }
}

export interface RequestOptions extends RequestInit {
  timeoutMs?: number
}

export interface ReadMeta {
  receivedAt: string
  generatedAt: string | null
  validUntil: string | null
  stale: boolean
}

export interface ReadSnapshot<T> {
  data: T
  meta: ReadMeta
}

function timestamp(value: string | null): string | null {
  return value && Number.isFinite(Date.parse(value)) ? new Date(value).toISOString() : null
}

/** Kept separate so existing callers continue receiving exactly their original data shape. */
export async function requestSnapshot<T>(
  path: string,
  init: RequestOptions = {},
): Promise<ReadSnapshot<T>> {
  const version = sessionVersion()
  const token = sessionStorage.getItem('capyiot.token')
  const { timeoutMs = 10000, signal, ...options } = init
  const method = (options.method ?? 'GET').toUpperCase()
  const connection = new AbortController()
  const cancel = () => connection.abort()
  signal?.addEventListener('abort', cancel, { once: true })
  if (signal?.aborted) cancel()
  let timedOut = false
  const timeout = setTimeout(() => {
    timedOut = true
    connection.abort()
  }, timeoutMs)
  try {
    const headers = new Headers(init.headers)
    if (
      !headers.has('X-CapyIoT-Legacy-View') &&
      (path.startsWith('/devices') || path.startsWith('/locations'))
    )
      headers.set('X-CapyIoT-Legacy-View', 'true')
    if (init.body) headers.set('Content-Type', 'application/json')
    if (!['GET', 'HEAD'].includes(method) && !headers.has('Idempotency-Key'))
      headers.set('Idempotency-Key', crypto.randomUUID())
    if (!['GET', 'HEAD'].includes(method)) {
      if (!headers.has('X-Request-Id')) headers.set('X-Request-Id', crypto.randomUUID())
      if (!headers.has('X-Correlation-Id'))
        headers.set('X-Correlation-Id', headers.get('X-Request-Id')!)
    }
    if (token) headers.set('Authorization', `Bearer ${token}`)
    let response: Response
    try {
      response = await fetch(`/api/v1${path}`, {
        ...options,
        method,
        headers,
        signal: connection.signal,
      })
    } catch {
      assertSession(version, token)
      if (signal?.aborted) throw new DOMException('读取已取消', 'AbortError')
      throw new ApiError(
        timedOut ? '请求超时，请稍后重试' : '请求未完成，请检查服务连接后重试',
        0,
        timedOut ? 'REQUEST_TIMEOUT' : 'NETWORK_ERROR',
      )
    }
    const result = (await response.json().catch(() => null)) as ApiResponse<T> | null
    // An old login's 401 (or success) must never clear or populate a newer login.
    assertSession(version, token)
    if (signal?.aborted) throw new DOMException('读取已取消', 'AbortError')
    if (timedOut) throw new ApiError('请求超时，请稍后重试', 0, 'REQUEST_TIMEOUT')
    if (!response.ok) {
      if (response.status === 401 && path !== '/auth/login') {
        sessionStorage.removeItem('capyiot.token')
        sessionStorage.removeItem('capyiot.session')
        window.dispatchEvent(new Event('capyiot:unauthorized'))
      }
      if (response.status === 403)
        window.dispatchEvent(new Event('capyiot:authorization-invalidated'))
      throw new ApiError(
        result?.message ?? '请求失败，请稍后重试',
        response.status,
        result?.code,
        result?.details,
      )
    }
    if (!result || result.code !== 'OK')
      throw new ApiError('服务响应格式异常', 502, 'INVALID_RESPONSE')
    if (!['GET', 'HEAD'].includes(method) && !path.startsWith('/auth/')) invalidateReads('write')
    return {
      data: result.data,
      meta: {
        receivedAt: new Date().toISOString(),
        generatedAt: timestamp(response.headers.get('X-CapyIoT-Generated-At')),
        validUntil: timestamp(response.headers.get('X-CapyIoT-Valid-Until')),
        stale: response.headers.get('X-CapyIoT-Stale') === 'true',
      },
    }
  } finally {
    clearTimeout(timeout)
    signal?.removeEventListener('abort', cancel)
  }
}

export async function request<T>(path: string, init: RequestOptions = {}): Promise<T> {
  return (await requestSnapshot<T>(path, init)).data
}
