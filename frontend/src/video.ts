import { ref } from 'vue'
import { ApiError, request } from './api'
import { loadMe, me, allowed, parkPath, type Me } from './authorization'
export { loadMe, me, allowed, type Me }

export interface Page<T> {
  items: T[]
  total: number
  page: number
  size: number
}
export interface Area {
  status?: string
  areaId: string
  areaCode: string
  name: string
  parentAreaId: string | null
  areaType: string
  version: number
}
export interface Device {
  deviceId: string
  assetCode: string
  deviceType: 'IPC' | 'NVR' | 'SWITCH'
  name: string
  areaId: string
  areaName: string
  managedSource?: 'SIMULATOR' | 'HIKVISION'
  manufacturer?: string | null
  model?: string | null
  managementIp?: string | null
  serialNumber?: string | null
  cameraConnection?: {
    collectorId: string
    expectedSerial?: string
    enabled: boolean
    version: number
  }
  cameraObservation?: {
    collectorId: string
    deviceAccess: string
    streamStatus: string
    checkedAt: string
    receivedAt: string
    monitoringStatus: 'RUNNING' | 'INTERRUPTED'
    model?: string | null
    firmware?: string | null
    serialNumber?: string | null
  }
  assetStatus: string
  connectivityStatus: string
  operatingMode: string
  dataFreshness: string
  healthStatus: string
  healthAvailability?: 'AVAILABLE' | 'INCOMPLETE' | 'UNAVAILABLE' | 'NOT_QUERIED'
  healthCheckedAt?: string | null
  healthSourceVersion?: number | null
  version: number
  lastHeartbeatReceivedAt: string | null
  lastBusinessDataReceivedAt: string | null
  capabilities?: Record<string, boolean>
  networkDependencies?: Relation[]
  powerDependencies?: Relation[]
  videoChannels?: Relation[]
  monitoringPointBindings?: Binding[]
}
export interface Binding {
  bindingId: string
  monitoringPointId: string
  ipcDeviceId: string
  validFrom: string
  validTo: string | null
  version: number
}
export interface Point {
  monitoringPointId: string
  pointCode: string
  name: string
  areaId: string
  version: number
  status: string
}
export interface Relation {
  relationId: string
  relationType: string
  sourceDeviceId: string
  targetDeviceId: string
  version: number
  upstreamPortRef?: string
  poePort?: string
  channelNo?: number
}
export interface Topology {
  nodes: Device[]
  relations: Relation[]
  completeness: string
  asOf: string
}
export interface Evidence {
  evidenceId: string
  eventId: string
  receivedAt: string
  occurredAt?: string
  evidenceType?: string
  anomalyId?: string
  summaryJson?: unknown
}
export interface Diagnosis {
  kind: 'UPSTREAM' | 'DEVICE' | 'STREAM' | 'RECORDING' | 'INSUFFICIENT' | 'RECOVERED'
  priorityDeviceId: string | null
  summary: string
  supportingEvidence: string[]
  counterEvidence: string[]
  nextSteps: string[]
  evidenceIds: string[]
  observedAt: string | null
}
export interface Anomaly {
  diagnosis?: Diagnosis | null
  anomalyId: string
  deviceId: string
  anomalyType: string
  resourceKey: string
  status: string
  severity: string
  lastObservedAt: string
  version: number
  evidenceReferences?: Evidence[]
}
export interface CorrelationCandidate {
  candidateId: string
  candidateRootDeviceId: string | null
  evidencePathCompleteness?: 'COMPLETE' | 'INCOMPLETE'
  evidencePathJson: {
    upstreamSwitchId: string
    downstreamDeviceId: string
    downstreamObservedAt?: string
    rootObservedAt?: string
    deltaSeconds?: number
  }[]
  windowSeconds?: number
  missingEvidence?: string[]
  lateClues?: { deviceId: string; observedAt: string; reason: string }[]
}
export interface Incident {
  diagnosis?: Diagnosis | null
  incidentId: string
  incidentNo: string
  title: string
  priority: string
  status: string
  rootCauseStatus: string
  version: number
  candidateRootDeviceId: string | null
  confirmedRootCauseText: string | null
  openedAt: string
  impactSnapshot?: { actualDeviceIds: string[] }
  anomalyLinks?: { anomalyId: string; deviceId: string; unlinkedAt?: string | null }[]
  correlationCandidates?: CorrelationCandidate[]
  evidenceReferences?: Evidence[]
  workOrders?: { workOrderId: number; workOrderNo: string; status: string }[] | null
  workOrdersAvailability?: 'AVAILABLE' | 'INCOMPLETE' | 'UNAVAILABLE'
  workOrdersCheckedAt?: string
  pendingWorkOrderOperations?: string[]
  noDispatchReason?: string
  noDispatchAt?: string
}
export interface IssueDevice {
  healthReason?: string | null
  healthObservedAt?: string | null
  deviceId: string
  name: string
  assetCode: string
  areaId: string | null
  areaPath: string | null
  connectivityStatus: string
  healthStatus: string
}
export function issuePath(key: string) {
  if (!/^(anomaly|incident):[A-Za-z0-9_-]{1,64}$/.test(key)) throw new ApiError('异常来源无效', 400)
  // The public path normalizer intentionally rejects escaped delimiters.
  return '/issues/' + key
}
export interface Issue {
  issueKey: string
  sourceType: 'anomaly' | 'incident'
  sourceId: string
  title: string
  priority: string
  nativeStatus: string
  stage: 'TODO' | 'IN_PROGRESS' | 'WAITING_CONFIRM' | 'ENDED'
  version: number
  openedAt: string
  devices: IssueDevice[]
  affectedCount: number
  currentCondition: 'HEALTHY' | 'ABNORMAL' | 'UNKNOWN'
  conditionAvailability: string
  workOrdersAvailability: string
  workOrderProgress: { total: number; active: number; verifying: number; pending: number } | null
  nextAction: string
  detail?: Incident & Anomaly
  handlingHistory?: { type: string; at: string; reason: string; by: string }[]
}
export const issueStages: Record<string, string> = {
  ACTIVE: '全部待办',
  TODO: '待处理',
  IN_PROGRESS: '处理中',
  WAITING_CONFIRM: '待确认',
  ENDED: '已结束',
}
export const issueConditions: Record<string, string> = {
  HEALTHY: '设备已恢复',
  ABNORMAL: '异常持续',
  UNKNOWN: '状态待核实',
}
export interface DeviceItem {
  deviceId: string
  deviceRole: string
  issueDescription: string
  deviceNameSnapshot: string
  assetCodeSnapshot: string
}
export interface Order {
  workOrderId: string
  workOrderNo: string
  sourceType: string
  incidentId: string | null
  title: string
  description: string
  priority: string
  status: string
  version: number
  assignedRepairerId: string | null
  designatedAcceptorId: string | null
  workCycleNo: number
  expectedResult: string
  completionSummary: string | null
  createdAt: string
  deviceItems: DeviceItem[]
  repairRecords?: {
    recordId: string
    recordType: string
    content: string
    operatorId: string
    recordedAt: string
  }[]
  acceptanceRecords?: {
    acceptanceId: string
    result: string
    comment: string
    acceptorId: string
    acceptedAt: string
    workCycleNo: number
  }[]
  statusHistory?: {
    action: string
    toStatus: string
    actor: string
    remark: string
    createdAt: string
  }[]
}
export interface Event {
  deviceName?: string
  assetCode?: string
  eventId: string
  deviceId: string
  eventType: string
  streamKey: string
  sequence: number
  sessionEpoch: number
  occurredAt: string
  receivedAt: string
  processingStatus: string
  traceId: string
  payload?: unknown
}
window.addEventListener('capyiot:unauthorized', () => {
  me.value = null
  pending.clear()
})
export function core<T>(path: string, init: RequestInit = {}) {
  // Backend remains authoritative; a different login must not reuse cached permissions or command keys.
  const headers = new Headers(init.headers)
  headers.set('X-CapyIoT-Legacy-View', 'false')
  return request<T>((init.method ?? 'GET').toUpperCase() === 'GET' ? parkPath(path) : path, {
    ...init,
    headers,
  })
}
const pending = new Map<string, string>()
let sessionGeneration = 0
// Keep the exact unresolved command in memory for this login, including its original key.
export const uncertainWorkOrder = ref<{
  path: string
  content: string
  method: string
  operationId?: string
} | null>(null)
export interface WorkOperation {
  operationId: string
  state: string
  workOrderId: string | null
  checkedAt: string
}
export async function restoreWorkOperation(id: string) {
  const generation = sessionGeneration
  const result = await core<
    WorkOperation & { retryPath?: string; retryBody?: string; idempotencyKey?: string }
  >('/workorder-operations/' + encodeURIComponent(id))
  if (generation !== sessionGeneration) throw new ApiError('会话已变化，请重新加载', 401)
  if (
    result.retryPath &&
    result.retryBody &&
    result.idempotencyKey &&
    !['COMMITTED', 'ABORTED'].includes(result.state)
  ) {
    const content =
      typeof result.retryBody === 'string'
        ? JSON.stringify(JSON.parse(result.retryBody))
        : JSON.stringify(result.retryBody)
    uncertainWorkOrder.value = { path: result.retryPath, content, method: 'POST', operationId: id }
    pending.set('POST' + result.retryPath + content, result.idempotencyKey)
  }
  return result
}
export async function checkWorkOperation() {
  const command = uncertainWorkOrder.value
  const generation = sessionGeneration
  if (!command?.operationId) return null
  const result = await core<WorkOperation>(
    '/workorder-operations/' + encodeURIComponent(command.operationId),
  )
  if (generation !== sessionGeneration) throw new ApiError('会话已变化，请重新加载', 401)
  if (result.operationId !== command.operationId)
    throw new ApiError('操作状态响应不匹配，请保留原请求继续核对', 502)
  if (['COMMITTED', 'ABORTED'].includes(result.state)) {
    pending.delete(command.method + command.path + command.content)
    uncertainWorkOrder.value = null
  }
  return result
}
export async function retryWorkOrderCommand() {
  const unresolved = uncertainWorkOrder.value
  if (!unresolved) return null
  return command<{ workOrderId?: string }>(
    unresolved.path,
    JSON.parse(unresolved.content),
    unresolved.method,
  )
}
window.addEventListener('capyiot:unauthorized', () => {
  sessionGeneration++
  uncertainWorkOrder.value = null
})
window.addEventListener('capyiot:session-changed', () => {
  sessionGeneration++
  me.value = null
  pending.clear()
  uncertainWorkOrder.value = null
})
window.addEventListener('capyiot:authorization-invalidated', () => {
  sessionGeneration++
  pending.clear()
  uncertainWorkOrder.value = null
})
export async function command<T>(path: string, body: unknown, method = 'POST'): Promise<T> {
  const generation = sessionGeneration
  const unresolved = uncertainWorkOrder.value
  const content = JSON.stringify(body),
    signature = method + path + content
  if (
    path.startsWith('/workorder') &&
    uncertainWorkOrder.value &&
    signature !==
      uncertainWorkOrder.value.method +
        uncertainWorkOrder.value.path +
        uncertainWorkOrder.value.content
  )
    throw new ApiError('请先核对上一笔工单操作的结果', 409, 'PREVIOUS_COMMAND_UNRESOLVED')
  const key = pending.get(signature) ?? crypto.randomUUID()
  pending.set(signature, key)
  try {
    const result = await core<T>(path, {
      method,
      body: content,
      headers: { 'Idempotency-Key': key },
    })
    if (generation !== sessionGeneration) throw new DOMException('会话已变化', 'AbortError')
    pending.delete(signature)
    if (path.startsWith('/workorder')) uncertainWorkOrder.value = null
    return result
  } catch (error) {
    if (generation !== sessionGeneration) throw error
    // Unknown network outcomes reuse their original key on a retry of the same command.
    if (
      error instanceof ApiError &&
      error.status >= 400 &&
      error.status < 500 &&
      (!path.startsWith('/workorder') ||
        !unresolved ||
        error.code === 'WORKORDER_OPERATION_ABORTED')
    ) {
      pending.delete(signature)
      if (path.startsWith('/workorder')) uncertainWorkOrder.value = null
    } else if (path.startsWith('/workorder')) {
      const id =
        (error instanceof ApiError ? error.details.operationId : undefined) ??
        unresolved?.operationId
      uncertainWorkOrder.value = {
        path,
        content,
        method,
        ...(typeof id === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(id) ? { operationId: id } : {}),
      }
    }
    throw error
  }
}
export function query(values: Record<string, string | number | undefined>) {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(values))
    if (value !== undefined && value !== '') params.set(key, String(value))
  return params.toString()
}
export const labels: Record<string, string> = {
  NO_DISPATCH: '无需派修',
  PREPARED: '已受理，待核对',
  RESERVED: '已预约，待完成',
  COMMITTED: '操作已完成',
  ABORTED: '操作已终止',
  RECONCILIATION_REQUIRED: '结果待核对',
  IPC: '网络摄像机',
  NVR: '录像存储主机',
  SWITCH: '交换机',
  REGISTERED: '待投用',
  IN_SERVICE: '使用中',
  OUT_OF_SERVICE: '停用',
  RETIRED: '已退役',
  ONLINE: '在线',
  OFFLINE: '离线',
  UNKNOWN: '未知',
  NORMAL: '正常',
  LOW_POWER: '低功耗',
  NO_DATA: '暂无数据',
  FRESH: '数据新鲜',
  STALE: '数据陈旧',
  HEALTHY: '已监测项正常',
  WARNING: '预警',
  FAULT: '故障',
  ACTIVE: '活动中',
  RECOVERED: '已恢复',
  DISMISSED: '已排除',
  PENDING_REVIEW: '待研判',
  OPEN: '待处理',
  PROCESSING: '处理中',
  PENDING_CLOSE: '待关闭',
  CLOSED: '已关闭',
  REJECTED: '已拒绝',
  UNCONFIRMED: '候选根因，待确认',
  CONFIRMED: '已确认',
  ASSIGNED: '已指派',
  ACCEPTED: '已接单',
  IN_PROGRESS: '维修中',
  VERIFYING: '待独立验收',
  RETURNED: '已退回',
  CANCELLED: '已取消',
  MANUAL: '独立工单',
  INCIDENT: '关联故障',
  NETWORK: '网络依赖',
  POWER: 'PoE 供电',
  VIDEO: '录像通道',
  STATUS_OBSERVATION: '状态观察',
  CAMERA_REPORT: '摄像头检测',
  DEVICE_FAULT: '设备故障',
  DEVICE_RECOVERED: '设备恢复',
  APPLIED: '已应用',
  IGNORED_STALE: '已忽略旧序号',
  DEVICE_CONNECTION_LOST: '设备失联',
  CAMERA_NO_VIDEO: '摄像机无视频信号',
  CAMERA_STREAM_UNAVAILABLE: '摄像头视频取流失败',
  SWITCH_DEVICE_ERROR: '交换机设备异常',
  SWITCH_PORT_LINK_DOWN: '交换机端口断链',
  SWITCH_POE_FAULT: '交换机供电异常',
  NVR_RECORDING_STOPPED: '录像停止',
  PASS: '验收通过',
  RETURN: '退回维修',
  DIAGNOSIS: '故障诊断',
  ACTION: '维修操作',
  RESULT: '处置结果',
  NOTE: '补充记录',
}
export const label = (value: string | null | undefined) => (value ? (labels[value] ?? value) : '—')
