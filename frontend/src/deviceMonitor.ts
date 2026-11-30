import type { Device, Relation } from './video'
export interface MonitorSnapshot {
  nodes: Device[]
  relations: Relation[]
  total: number
  page: number
  size: number
  asOf: string
  relationCoverage: 'PAGE_ONLY' | 'CONTEXT'
  relationsTruncated: boolean
}
export interface MonitorChange {
  deviceId: string
  name: string
  from: string
  to: string
  at: string
  dimension: '连接' | '健康'
}
/** Stable layered layout; cycle/unconnected nodes are retained and the walk always terminates. */
export function monitorPositions(devices: Device[], relations: Relation[]) {
  const ids = new Set(devices.map((d) => d.deviceId)),
    levels = new Map<string, number>(),
    incoming = new Map(devices.map((d) => [d.deviceId, 0]))
  const edges = relations.filter((r) => ids.has(r.sourceDeviceId) && ids.has(r.targetDeviceId))
  for (const r of edges) incoming.set(r.targetDeviceId, (incoming.get(r.targetDeviceId) ?? 0) + 1)
  const queue = [...ids].filter((id) => !incoming.get(id)).sort(),
    visited = new Set<string>()
  while (queue.length) {
    const id = queue.shift()!
    if (visited.has(id)) continue
    visited.add(id)
    for (const r of edges.filter((e) => e.sourceDeviceId === id)) {
      levels.set(
        r.targetDeviceId,
        Math.max(levels.get(r.targetDeviceId) ?? 0, (levels.get(id) ?? 0) + 1),
      )
      incoming.set(r.targetDeviceId, incoming.get(r.targetDeviceId)! - 1)
      if (incoming.get(r.targetDeviceId) === 0) queue.push(r.targetDeviceId)
    }
  }
  const groups = new Map<number, string[]>()
  for (const id of [...ids].sort()) {
    const level = visited.has(id) ? (levels.get(id) ?? 0) : 0
    if (!groups.has(level)) groups.set(level, [])
    groups.get(level)!.push(id)
  }
  const result = new Map<string, { x: number; y: number }>(),
    width = Math.max(1, ...[...groups.values()].map((g) => Math.min(5, g.length))) * 210
  let y = 35
  for (const [, group] of [...groups].sort((a, b) => a[0] - b[0])) {
    const columns = Math.min(5, group.length)
    group.forEach((id, i) =>
      result.set(id, {
        x: (width - columns * 210) / 2 + (i % 5) * 210 + 20,
        y: y + Math.floor(i / 5) * 125,
      }),
    )
    y += Math.ceil(group.length / 5) * 125 + 70
  }
  return result
}
export function changedDevices(before: Device[], after: Device[], at: string): MonitorChange[] {
  const old = new Map(before.map((d) => [d.deviceId, d])),
    changes: MonitorChange[] = []
  for (const d of after) {
    const previous = old.get(d.deviceId)
    if (!previous) continue
    if (previous.connectivityStatus !== d.connectivityStatus)
      changes.push({
        deviceId: d.deviceId,
        name: d.name,
        from: previous.connectivityStatus,
        to: d.connectivityStatus,
        at,
        dimension: '连接',
      })
    if (
      previous.healthAvailability === 'AVAILABLE' &&
      d.healthAvailability === 'AVAILABLE' &&
      previous.healthStatus !== d.healthStatus
    )
      changes.push({
        deviceId: d.deviceId,
        name: d.name,
        from: previous.healthStatus,
        to: d.healthStatus,
        at,
        dimension: '健康',
      })
  }
  return changes
}
