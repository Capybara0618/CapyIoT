import type { AgentAnswer, EvidenceReference } from './agentChat'

const identity = (value: unknown): value is string =>
  typeof value === 'string' && /^[A-Za-z0-9_-]{1,64}$/.test(value)

const uuid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i
export function objectAliases(references: EvidenceReference[]) {
  const ids = new Set(
    references.flatMap((r) => (r.sourceObjects ?? []).map((o) => o.sourceId)).filter(identity),
  )
  const prefixes = new Map<string, number>()
  for (const id of ids) {
    const prefix = id.slice(0, 8).toLowerCase()
    prefixes.set(prefix, (prefixes.get(prefix) ?? 0) + 1)
  }
  const names = new Map<string, Set<string>>()
  for (const ref of references) {
    for (const obj of ref.sourceObjects ?? []) {
      const name = obj.currentName?.trim()
      if (obj.sourceType !== 'DEVICE' || !name || name.length > 80 || /[\p{C}]/u.test(name))
        continue
      const variants = names.get(obj.sourceId) ?? new Set<string>()
      variants.add(name)
      names.set(obj.sourceId, variants)
    }
  }
  const aliases = new Map<string, string>()
  for (const id of ids) {
    const prefix = id.slice(0, 8)
    if (uuid.test(id) && prefixes.get(prefix.toLowerCase()) === 1) {
      const labels = names.get(id)
      const short = prefix + '…'
      aliases.set(id, labels?.size === 1 ? '「' + [...labels][0] + '」(' + short + ')' : short)
    }
  }
  return aliases
}

// Only standalone identifiers in prose. Keep paths, URL queries and composite keys intact.
export function objectTextParts(text: string, aliases: ReadonlyMap<string, string>) {
  if (!aliases.size) return [text]
  return text.split(/(?<![^\s，、（「【,])([a-f0-9-]{36})(?=$|[\s，。；、）」】,])/i)
}

// Only UTC instants in prose. Leave identifiers, paths, query strings and other offsets intact.
const utcInstant =
  /(?<=^|[\s\p{Script=Han}，。；、：（「【“‘～—,;("']|\[)(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d+)?(?:Z|\+00:?00)(?=$|[\s\p{Script=Han}，。；、：？！）」】”’～—,;)"'\]]|\.(?=\s|$))/gu

const pad = (value: number) => String(value).padStart(2, '0')

export function timeTextParts(text: string) {
  const parts: (string | { raw: string; label: string })[] = []
  let start = 0
  for (const match of text.matchAll(utcInstant)) {
    const [raw, seconds] = match
    const date = new Date(seconds + 'Z')
    // Date may normalize impossible days or 24:00 into the following day.
    if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 19) !== seconds) continue
    const offset = -date.getTimezoneOffset()
    const minutes = Math.abs(offset)
    const zone = offset
      ? 'UTC' + (offset > 0 ? '+' : '-') + pad(Math.floor(minutes / 60)) + ':' + pad(minutes % 60)
      : 'UTC'
    const day = [
      String(date.getFullYear()).padStart(4, '0'),
      pad(date.getMonth() + 1),
      pad(date.getDate()),
    ]
    const time = [date.getHours(), date.getMinutes(), date.getSeconds()].map(pad).join(':')
    if (match.index > start) parts.push(text.slice(start, match.index))
    parts.push({ raw, label: day.join('-') + ' ' + time + ' ' + zone })
    start = match.index + raw.length
  }
  if (start < text.length) parts.push(text.slice(start))
  return parts
}

export function visibleAnswer(
  answer: unknown,
  references: EvidenceReference[],
): AgentAnswer | null {
  if (!answer || typeof answer !== 'object') return null
  const value = answer as Record<string, unknown>
  const ids = new Set(references.map((item) => item.evidenceId))
  for (const field of ['facts', 'inferences', 'recommendations', 'unknowns']) {
    const entries = value[field]
    if (!Array.isArray(entries) || entries.length > 20) return null
    if (field === 'facts' || field === 'inferences') {
      if (
        entries.some(
          (item) =>
            !item ||
            typeof item.statement !== 'string' ||
            item.statement.length > 2000 ||
            !Array.isArray(item.evidenceIds) ||
            !item.evidenceIds.length ||
            item.evidenceIds.some((id: unknown) => !identity(id) || !ids.has(id)),
        )
      )
        return null
    } else if (entries.some((item) => typeof item !== 'string' || item.length > 4000)) return null
  }
  return value as unknown as AgentAnswer
}

// Keep the link key and route tied to the verified source, even for namesakes.
export function deviceDisplayNames(refs: EvidenceReference[]) {
  const names = new Map<string, Set<string>>()
  const owners = new Map<string, Set<string>>()
  for (const ref of refs)
    for (const obj of ref.sourceObjects ?? []) {
      const name = obj.currentName?.trim()
      if (
        obj.sourceType !== 'DEVICE' ||
        !identity(obj.sourceId) ||
        !name ||
        name.length > 80 ||
        /[\p{C}]/u.test(name)
      )
        continue
      if (!names.has(obj.sourceId)) names.set(obj.sourceId, new Set())
      if (!owners.has(name)) owners.set(name, new Set())
      names.get(obj.sourceId)!.add(name)
      owners.get(name)!.add(obj.sourceId)
    }
  const result = new Map<string, string>()
  for (const [id, values] of names) {
    const name = [...values][0]
    if (values.size === 1 && name)
      result.set(id, owners.get(name)?.size === 1 ? name : name + ' · ' + id)
  }
  return result
}
export function evidenceLinks(reference: EvidenceReference) {
  const links: { label: string; path: string; query: Record<string, string> }[] = []
  for (const object of (reference.sourceObjects ?? []).slice(0, 8)) {
    if (
      !identity(object.sourceId) ||
      !['DEVICE', 'INCIDENT', 'WORK_ORDER', 'ANOMALY'].includes(object.sourceType)
    )
      continue
    const target = {
      DEVICE: { path: '/devices', label: '设备' },
      INCIDENT: { path: '/alarms', label: '故障' },
      ANOMALY: { path: '/alarms', label: '异常' },
      WORK_ORDER: { path: '/workorders', label: '工单' },
    }[object.sourceType as 'DEVICE' | 'INCIDENT' | 'WORK_ORDER' | 'ANOMALY']
    if (target)
      links.push({
        ...target,
        label: target.label + ' ' + object.sourceId,
        query: ['INCIDENT', 'ANOMALY'].includes(object.sourceType)
          ? { issueKey: object.sourceType.toLowerCase() + ':' + object.sourceId }
          : { id: object.sourceId },
      })
  }
  const device = reference.sourceObjects?.find(
    (item) => item.sourceType === 'DEVICE' && identity(item.sourceId),
  )
  if (reference.toolName === 'get_topology_context' && device)
    links.unshift({
      label: '查看关联拓扑',
      path: '/topology',
      query: { deviceId: device.sourceId },
    })
  return links
}

const dimensions: Record<string, string> = {
  DEVICE_MATCH: '匹配设备',
  CONNECTIVITY: '连接',
  CONNECTIVITY_CHANGE: '连接变化',
  MONITORING: '监测',
  ACCESS: '设备访问',
  STREAM: '视频取流',
  ANOMALY: '异常',
  INCIDENT: '故障',
  ORDER: '工单',
  REPAIR: '维修记录',
  ACCEPTANCE: '验收',
  ROOT_CAUSE: '根因',
  ORDER_INCIDENT: '关联故障',
  DIAGNOSIS: '排查方向',
  DISPOSITION: '处置',
  NETWORK: '网络上联',
  POWER: '供电上游',
  VIDEO: '录像关联',
  COMMON_UPSTREAM: '共同上联的下游',
  LINKED_DEVICES: '关联设备',
  RESULT_COUNT: '匹配记录',
  PAGE: '本次返回 / 全部',
}
const stateNames: Record<string, string> = {
  ONLINE: '在线',
  OFFLINE: '离线',
  UNKNOWN: '未知',
  RUNNING: '监测中',
  INTERRUPTED: '监测中断',
  UNREACHABLE: '不可达',
  AUTH_FAILED: '认证失败',
  VERIFYING: '待核实',
  NOT_CHECKED: '未检查',
  ERROR: '出错',
  UNAVAILABLE: '不可用',
  OPEN: '待处理',
  ACTIVE: '活动中',
  RECOVERED: '已恢复',
  CLOSED: '已关闭',
  PROCESSING: '处理中',
  NO_DISPATCH: '无需派修',
  CONFIRMED: '已确认',
  UNCONFIRMED: '未确认',
  CANDIDATE: '候选',
  ASSIGNED: '已派发',
  IN_PROGRESS: '维修中',
  PASS: '验收通过',
  REJECTED: '已拒绝',
  PENDING_REVIEW: '待研判',
  PENDING_CLOSE: '待关闭',
}
export function observationText(kind: string, value: string) {
  if (!Object.hasOwn(dimensions, kind)) return null
  const label = dimensions[kind]
  if (kind === 'DIAGNOSIS') {
    const directions: Record<string, string> = {
      UPSTREAM: '上联设备及影响范围',
      DEVICE: '设备接入与供电',
      STREAM: '取流鉴权与媒体通路',
      RECORDING: '录像通道与写入',
      INSUFFICIENT: '证据不足，暂缓定位',
      RECOVERED: '已恢复，需核实处置记录',
    }
    return Object.hasOwn(directions, value) ? label + ' · ' + directions[value] : null
  }
  if (kind === 'ORDER' && value === 'VERIFYING') return '工单 · 待验收'
  if (kind === 'ACCESS' && value === 'AVAILABLE') return '设备访问 · 可访问'
  if (kind === 'STREAM' && value === 'AVAILABLE') return '视频取流 · 采样时收到 RTP'
  const translate = (v: string) => (Object.hasOwn(stateNames, v) ? stateNames[v] : v)
  if (kind === 'CONNECTIVITY_CHANGE')
    return label + ' · ' + value.split('>').map(translate).join(' → ')
  const state = [
    'CONNECTIVITY',
    'MONITORING',
    'ACCESS',
    'STREAM',
    'ORDER',
    'INCIDENT',
    'ANOMALY',
    'ROOT_CAUSE',
    'DISPOSITION',
    'ACCEPTANCE',
  ].includes(kind)
  return label + ' · ' + (state ? translate(value) : value)
}

export function answerObjects(answer: AgentAnswer, references: EvidenceReference[]) {
  const selected = new Set(
    [...answer.facts, ...answer.inferences].flatMap((claim) => claim.evidenceIds),
  )
  const sources = references.filter((source) => selected.has(source.evidenceId))
  // Use the same order as the verified facts, even when a tool returned a different order.
  // displayOrder alone never authorizes a link. Only a matching source object can do so.
  const ordered = sources
    .flatMap((source) =>
      (source.displayOrder ?? []).flatMap(({ subjectId, position }) => {
        if (!Number.isSafeInteger(position) || position < 0 || !identity(subjectId)) return []
        const sourceObjects = source.sourceObjects.filter((o) => o.sourceId === subjectId)
        return evidenceLinks({ ...source, sourceObjects }).map((link) => ({ link, position }))
      }),
    )
    .sort((a, b) => a.position - b.position)
  const links = ordered.length ? ordered.map((item) => item.link) : sources.flatMap(evidenceLinks)
  const unique = new Map<string, ReturnType<typeof evidenceLinks>[number]>()
  for (const link of links) if (link.path !== '/topology') unique.set(link.label, link)
  return { items: Array.from(unique.values()), ordered: !!ordered.length }
}
