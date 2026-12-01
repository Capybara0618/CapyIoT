import { computed, ref } from 'vue'
import { ApiError, request } from './api'
import {
  abortedRead,
  invalidateReads,
  onReadInvalidated,
  readVersion,
  sessionVersion,
} from './readContext'
import { SharedReadPool } from './sharedReadPool'

export interface ScopeSummary {
  grantId: string
  roleCode: string
  scopeType: 'NONE' | 'PARK' | 'AREA_SUBTREE' | 'ASSIGNED_TO_ME'
  parkId: string | null
  rootAreaIds: string[]
  assignmentRelation: string | null
}
export interface Me {
  userId: string
  loginName: string
  displayName: string
  authorizationVersion: number
  permissionCodes: string[]
  roleCodes: string[]
  scopeSummaries: ScopeSummary[]
}
export const me = ref<Me | null>(null)
export const currentParkId = ref<string | null>(null)
export const authorizedParks = computed(() => [
  ...new Set(me.value?.scopeSummaries.map((g) => g.parkId).filter((p): p is string => !!p) ?? []),
])
export const allowed = (permission: string) =>
  computed(() => me.value?.permissionCodes.includes(permission) ?? false)
const identityReads = new SharedReadPool()
let verifiedAt = 0

onReadInvalidated((reason) => {
  if (reason === 'session' || reason === 'authorization') {
    me.value = null
    currentParkId.value = null
    verifiedAt = 0
    identityReads.clear()
  }
})

export async function loadMe(signal?: AbortSignal) {
  const generation = sessionVersion()
  const result = await identityReads.read<Me>(
    'identity:' + generation,
    (s) => request<Me>('/auth/me', { signal: s }),
    signal,
  )
  if (generation !== sessionVersion()) throw abortedRead()
  if (!Array.isArray(result.scopeSummaries) || !Number.isSafeInteger(result.authorizationVersion))
    throw new ApiError('身份范围响应不完整，请重新登录', 502, 'IDENTITY_INVALID')
  const prior = me.value
  if (
    prior &&
    (prior.userId !== result.userId || prior.authorizationVersion !== result.authorizationVersion)
  )
    invalidateReads('authorization')
  me.value = result
  verifiedAt = Date.now()
  const parks = authorizedParks.value
  if (!currentParkId.value || !parks.includes(currentParkId.value))
    currentParkId.value = parks[0] ?? null
  return result
}

export async function requireIdentity(signal?: AbortSignal) {
  if (!me.value || Date.now() - verifiedAt > 5000) await loadMe(signal)
  if (!me.value) throw abortedRead()
  return me.value
}

export function selectPark(parkId: string) {
  if (!authorizedParks.value.includes(parkId)) throw new ApiError('无权访问此园区', 403)
  if (parkId === currentParkId.value) return
  currentParkId.value = parkId
  invalidateReads('park')
}

export function authorizationKey() {
  if (!me.value) throw abortedRead()
  return JSON.stringify([
    sessionVersion(),
    readVersion(),
    me.value.userId,
    me.value.authorizationVersion,
    currentParkId.value,
    me.value.scopeSummaries,
  ])
}

export function parkPath(path: string) {
  const url = new URL(path, 'http://local')
  if (
    currentParkId.value &&
    /^\/(devices(?:\/summary)?|topology\/monitor|events|incidents|anomalies|issues|workorders|workorder-operations|audit-records|areas|monitoring-points)$/.test(
      url.pathname,
    ) &&
    !url.searchParams.has('parkId')
  )
    url.searchParams.set('parkId', currentParkId.value)
  return url.pathname + url.search
}
