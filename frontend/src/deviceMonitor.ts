import { cameraSignal } from './composables/useCameraSignal'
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
export function monitorTone(device: Device, now = Date.now()): MonitorTone {
  if (
    device.connectivityStatus === 'OFFLINE' ||
    (device.healthAvailability === 'AVAILABLE' && device.healthStatus === 'FAULT')
  )
    return 'fault'
  if (device.connectivityStatus !== 'ONLINE') return 'unknown'
  const signal = cameraSignal(device, now)
  if (signal) return signal.tone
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
export interface MonitorPort {
  id: string
  offset: number
}
/** Give each relation its own anchor, ordered by its opposite endpoint on the canvas. */
export function monitorPorts(
  id: string,
  relations: Relation[],
  positions: Map<string, { x: number; y: number }>,
) {
  const side = (outgoing: boolean): MonitorPort[] => {
    const opposite = (r: Relation) => (outgoing ? r.targetDeviceId : r.sourceDeviceId)
    const edges = relations
      .filter((r) => (outgoing ? r.sourceDeviceId : r.targetDeviceId) === id)
      .sort(
        (a, b) =>
          (positions.get(opposite(a))?.x ?? 0) - (positions.get(opposite(b))?.x ?? 0) ||
          a.relationId.localeCompare(b.relationId),
      )
    return edges.map((r, index) => ({
      id: (outgoing ? 'out:' : 'in:') + r.relationId,
      offset: 15 + ((index + 1) / (edges.length + 1)) * 70,
    }))
  }
  return { incoming: side(false), outgoing: side(true) }
}

/** Tidy a directed tree by subtree span; leaves with no lower branch can use row space. */
function treeLayout(ids: string[], edges: Relation[], byId: Map<string, Device>) {
  const children = new Map(ids.map((id) => [id, new Set<string>()]))
  const parents = new Map(ids.map((id) => [id, new Set<string>()]))
  for (const edge of edges) {
    children.get(edge.sourceDeviceId)!.add(edge.targetDeviceId)
    parents.get(edge.targetDeviceId)!.add(edge.sourceDeviceId)
  }
  const roots = ids.filter((id) => !parents.get(id)!.size)
  if (roots.length !== 1 || ids.some((id) => parents.get(id)!.size > 1)) return null
  const order = (a: string, b: string) =>
    (({ SWITCH: 0, NVR: 1, IPC: 2 })[byId.get(a)!.deviceType] ?? 3) -
      ({ SWITCH: 0, NVR: 1, IPC: 2 }[byId.get(b)!.deviceType] ?? 3) ||
    byId.get(a)!.assetCode.localeCompare(byId.get(b)!.assetCode) ||
    a.localeCompare(b)
  const widths = new Map<string, number>(),
    visiting = new Set<string>()
  const measure = (id: string): number => {
    if (visiting.has(id)) return Number.NaN
    visiting.add(id)
    const row = [...children.get(id)!].sort(order)
    const span = row.length
      ? row.reduce((sum, child) => sum + measure(child), 0) + (row.length - 1) * 32
      : 184
    visiting.delete(id)
    widths.set(id, span)
    return span
  }
  if (!Number.isFinite(measure(roots[0]!)) || widths.size !== ids.length) return null
  const positions = new Map<string, { x: number; y: number }>(),
    levels = new Map<number, string[]>()
  const place = (id: string, left: number, depth: number) => {
    positions.set(id, { x: left + (widths.get(id)! - 184) / 2, y: 48 + depth * 160 })
    if (!levels.has(depth)) levels.set(depth, [])
    levels.get(depth)!.push(id)
    let next = left
    for (const child of [...children.get(id)!].sort(order)) {
      place(child, next, depth + 1)
      next += widths.get(child)! + 32
    }
  }
  place(roots[0]!, 32, 0)
  // Center each parent above its actual children and compact terminal peers on that row.
  for (const [depth, row] of [...levels].sort((a, b) => b[0] - a[0])) {
    let previous: number | undefined
    for (const id of row) {
      const pos = positions.get(id)!,
        descendants = [...children.get(id)!].map((child) => positions.get(child)!.x)
      if (descendants.length) pos.x = (Math.min(...descendants) + Math.max(...descendants)) / 2
      else if (depth < levels.size - 1 && previous !== undefined) pos.x = previous + 216
      if (previous !== undefined) pos.x = Math.max(pos.x, previous + 216)
      previous = pos.x
    }
  }
  return {
    positions,
    width: Math.max(...[...positions.values()].map((p) => p.x)) + 216,
    height: 48 + (levels.size - 1) * 160 + 88 + 28,
  }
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
    let width = Math.max(...[...rows.values()].map((row) => Math.min(5, row.length))) * 214 + 32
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
          y: height + Math.floor(i / 5) * 160,
        }),
      )
      height += Math.ceil(row.length / 5) * 160
    }
    const tree = treeLayout(component, own, byId)
    if (tree) {
      local.clear()
      for (const [id, pos] of tree.positions) local.set(id, pos)
      width = tree.width
      height = tree.height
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
    const beside = components.length === 1 && x < 800 && unlinked.length <= 2,
      left = beside ? x : 28,
      top = beside ? y : components.length ? y + rowHeight + 42 : 48,
      columns = beside ? 1 : Math.min(8, unlinked.length),
      width = columns * 214 + 32,
      height = Math.ceil(unlinked.length / columns) * 112 + 70
    sections.push({
      id: 'unlinked',
      label: '本图未展示关联 · ' + unlinked.length + ' 台',
      x: left,
      y: top,
      width,
      height,
    })
    unlinked.forEach((id, i) =>
      positions.set(id, {
        x: left + 32 + (i % columns) * 214,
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
