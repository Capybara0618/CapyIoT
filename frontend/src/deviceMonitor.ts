import type { Device, Relation } from './video'
export interface MonitorSnapshot {
  nodes: Device[]
  relations: Relation[]
  total: number
  page: number
  size: number
  asOf: string
  relationCoverage: 'PAGE_ONLY' | 'CONTEXT' | 'OVERVIEW'
  relationsTruncated: boolean
  nodesTruncated?: boolean
  maxNodes?: number
}
export type MonitorTone = 'healthy' | 'fault' | 'warning' | 'unknown'
export function monitorTone(device: Device): MonitorTone {
  if (
    device.connectivityStatus === 'OFFLINE' ||
    (device.healthAvailability === 'AVAILABLE' && device.healthStatus === 'FAULT')
  )
    return 'fault'
  if (device.connectivityStatus !== 'ONLINE') return 'unknown'
  if (device.healthAvailability !== 'AVAILABLE' || device.healthStatus === 'UNKNOWN')
    return 'unknown'
  if (
    device.healthStatus === 'WARNING' ||
    device.dataFreshness !== 'FRESH' ||
    device.assetStatus !== 'IN_SERVICE'
  )
    return 'warning'
  return device.healthStatus === 'HEALTHY' ? 'healthy' : 'unknown'
}
export interface MonitorChange {
  deviceId: string
  name: string
  from: string
  to: string
  at: string
  dimension: '连接' | '健康'
}
/** Arrange connected components first, then unlinked nodes. No edges are synthesized. */
export function monitorLayout(devices: Device[], relations: Relation[]) {
  const byId = new Map(devices.map((d) => [d.deviceId, d])),
    adjacency = new Map(devices.map((d) => [d.deviceId, new Set<string>()]))
  const edges = relations.filter((r) => byId.has(r.sourceDeviceId) && byId.has(r.targetDeviceId))
  for (const edge of edges) {
    adjacency.get(edge.sourceDeviceId)!.add(edge.targetDeviceId)
    adjacency.get(edge.targetDeviceId)!.add(edge.sourceDeviceId)
  }
  const positions = new Map<string, { x: number; y: number }>(),
    sections: { id: string; label: string; x: number; y: number; width: number; height: number }[] =
      []
  const seen = new Set<string>(),
    components: string[][] = [],
    unlinked: string[] = []
  for (const id of [...byId.keys()].sort()) {
    if (seen.has(id)) continue
    if (!adjacency.get(id)!.size) {
      unlinked.push(id)
      seen.add(id)
      continue
    }
    const queue = [id],
      component: string[] = []
    seen.add(id)
    while (queue.length) {
      const current = queue.shift()!
      component.push(current)
      for (const next of adjacency.get(current)!)
        if (!seen.has(next)) {
          seen.add(next)
          queue.push(next)
        }
    }
    components.push(component)
  }
  let x = 28,
    y = 48,
    rowHeight = 0
  for (const [index, component] of components.entries()) {
    const ids = new Set(component),
      own = edges.filter((e) => ids.has(e.sourceDeviceId) && ids.has(e.targetDeviceId)),
      levels = new Map<string, number>()
    const roots = component.filter((id) => !own.some((e) => e.targetDeviceId === id)).sort()
    if (!roots.length) roots.push([...component].sort()[0]!)
    const queue = [...roots]
    for (const id of roots) levels.set(id, 0)
    while (queue.length) {
      const id = queue.shift()!
      for (const edge of own.filter((e) => e.sourceDeviceId === id))
        if (!levels.has(edge.targetDeviceId)) {
          levels.set(edge.targetDeviceId, levels.get(id)! + 1)
          queue.push(edge.targetDeviceId)
        }
    }
    for (const id of component) if (!levels.has(id)) levels.set(id, 0)
    const rows = new Map<number, string[]>()
    for (const id of component.sort()) {
      const level = levels.get(id)!
      if (!rows.has(level)) rows.set(level, [])
      rows.get(level)!.push(id)
    }
    const width = Math.max(...[...rows.values()].map((row) => Math.min(5, row.length))) * 214 + 32
    let height = 48
    const local = new Map<string, { x: number; y: number }>()
    const rank = new Map<string, number>()
    for (const [, row] of [...rows].sort((a, b) => a[0] - b[0])) {
      // Keep siblings together instead of letting random registration IDs cross branches.
      const parentRank = (id: string) => {
        const parents = own
          .filter((edge) => edge.targetDeviceId === id && rank.has(edge.sourceDeviceId))
          .map((edge) => rank.get(edge.sourceDeviceId)!)
        return parents.length ? Math.min(...parents) : 0
      }
      const typeRank = (id: string) =>
        ({ SWITCH: 0, NVR: 1, IPC: 2 })[byId.get(id)!.deviceType] ?? 3
      row.sort(
        (a, b) =>
          parentRank(a) - parentRank(b) ||
          typeRank(a) - typeRank(b) ||
          byId.get(a)!.assetCode.localeCompare(byId.get(b)!.assetCode) ||
          a.localeCompare(b),
      )
      const columns = Math.min(5, row.length)
      row.forEach((id, index) => rank.set(id, index))
      row.forEach((id, i) =>
        local.set(id, {
          x: (width - columns * 214) / 2 + (i % 5) * 214 + 16,
          y: height + Math.floor(i / 5) * 124,
        }),
      )
      height += Math.ceil(row.length / 5) * 124
    }
    if (x > 28 && x + width > 1760) {
      x = 28
      y += rowHeight + 30
      rowHeight = 0
    }
    const root = byId.get(roots[0]!)!
    sections.push({
      id: 'connected-' + index,
      label: root.name + ' · 关联设备',
      x,
      y,
      width,
      height: height + 12,
    })
    for (const [id, pos] of local) positions.set(id, { x: pos.x + x, y: pos.y + y })
    x += width + 30
    rowHeight = Math.max(rowHeight, height + 12)
  }
  if (unlinked.length) {
    const top = components.length ? y + rowHeight + 42 : 48,
      columns = Math.min(8, unlinked.length),
      width = columns * 214 + 32,
      height = Math.ceil(unlinked.length / columns) * 112 + 70
    sections.push({
      id: 'unlinked',
      label: '本图未展示关联 · ' + unlinked.length + ' 台',
      x: 28,
      y: top,
      width,
      height,
    })
    unlinked.forEach((id, i) =>
      positions.set(id, {
        x: 60 + (i % columns) * 214,
        y: top + 48 + Math.floor(i / columns) * 112,
      }),
    )
  }
  return { positions, sections }
}
export function monitorPositions(devices: Device[], relations: Relation[]) {
  return monitorLayout(devices, relations).positions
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
