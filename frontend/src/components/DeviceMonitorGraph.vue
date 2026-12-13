<script setup lang="ts">
import { computed, watch, shallowRef, ref, onMounted, onBeforeUnmount } from 'vue'
import {
  VueFlow,
  Background,
  Controls,
  MiniMap,
  type Node,
  type Edge,
  type VueFlowInstance,
} from '@xyflow/vue'
import { cameraSignal } from '../composables/useCameraSignal'
import { label, type Device, type Relation, type Area } from '../video'
import { monitorLayout, monitorPorts, monitorTone, type MonitorPort } from '../deviceMonitor'
import MonitorRelationEdge from './MonitorRelationEdge.vue'
import { Layers } from 'lucide-vue-next'
import MonitorDeviceNode from './MonitorDeviceNode.vue'
import '@xyflow/vue/style.css'
const props = defineProps<{
  now: number
  devices: Device[]
  relations: Relation[]
  kind: string
  selectedId: string
  changed: string[]
  heartbeat: string[]
  groupAreas?: boolean
  areas?: Area[]
  motion?: boolean
}>()
defineEmits<{ select: [id: string]; area: [id: string] }>()
const flow = shallowRef<VueFlowInstance>(),
  layout = shallowRef(
    monitorLayout(
      props.devices,
      props.relations.filter((r) => r.relationType === props.kind),
    ),
  )
const root = ref<HTMLElement | null>(null)
let observer: ResizeObserver | undefined
let width = 0
onMounted(() => {
  observer = new ResizeObserver((entries) => {
    const next = entries[0]?.contentRect.width ?? 0
    if (width && Math.abs(next - width) > 20) frame()
    width = next
  })
  if (root.value) observer.observe(root.value)
})
onBeforeUnmount(() => observer?.disconnect())
const relevant = computed(() => props.relations.filter((r) => r.relationType === props.kind))
const fingerprint = computed(
  () =>
    props.kind +
    ':' +
    props.devices
      .map((d) => d.deviceId)
      .sort()
      .join('|') +
    ':' +
    relevant.value
      .map((r) => r.relationId)
      .sort()
      .join('|'),
)
watch(
  fingerprint,
  () => {
    layout.value = monitorLayout(props.devices, relevant.value)
    frame()
  },
  { flush: 'post' },
)
const connected = computed(() => {
  const ids = new Set<string>([props.selectedId])
  for (const r of relevant.value)
    if (r.sourceDeviceId === props.selectedId || r.targetDeviceId === props.selectedId) {
      ids.add(r.sourceDeviceId)
      ids.add(r.targetDeviceId)
    }
  return ids
})
const grouped = computed(() => !!props.groupAreas && props.devices.length > 16)
function areaName(id: string, fallback: string) {
  const names: string[] = [],
    seen = new Set<string>()
  let area = props.areas?.find((a) => a.areaId === id)
  while (area && !seen.has(area.areaId)) {
    seen.add(area.areaId)
    names.unshift(area.name)
    area = props.areas?.find((a) => a.areaId === area!.parentAreaId)
  }
  return names.length ? names.join(' / ') : fallback
}
const areaGroups = computed(() => {
  const result = new Map<string, Device[]>()
  for (const device of props.devices) {
    if (!result.has(device.areaId)) result.set(device.areaId, [])
    result.get(device.areaId)!.push(device)
  }
  return [...result].map(([id, devices], index) => ({
    id: 'area:' + id,
    type: 'area',
    position: { x: (index % 3) * 235 + 30, y: Math.floor(index / 3) * 165 + 30 },
    data: {
      areaId: id,
      name: areaName(id, devices[0]!.areaName),
      count: devices.length,
      alerts: devices.filter((d) => ['fault', 'warning'].includes(monitorTone(d, props.now)))
        .length,
      offline: devices.filter((d) => d.connectivityStatus === 'OFFLINE').length,
    },
  }))
})
const nodes = computed<Node[]>(() =>
  grouped.value
    ? areaGroups.value
    : [
        ...layout.value.sections.map((section) => ({
          id: 'monitor-section-' + section.id,
          type: 'section',
          position: { x: section.x, y: section.y },
          data: { label: section.label },
          style: {
            width: section.width + 'px',
            height: section.height + 'px',
            pointerEvents: 'none' as const,
          },
          zIndex: -1,
          selectable: false,
          focusable: false,
          draggable: false,
        })),
        ...props.devices.map((d) => ({
          id: d.deviceId,
          type: 'monitor',
          position: layout.value.positions.get(d.deviceId) ?? { x: 0, y: 0 },
          selected: props.selectedId === d.deviceId,
          draggable: false,
          connectable: false,
          ariaLabel: d.name + '，' + statusText(d),
          data: {
            device: d,
            tone: monitorTone(d, props.now),
            state: statusText(d),
            changed: props.changed.includes(d.deviceId),
            heartbeat: props.heartbeat.includes(d.deviceId),
            dimmed: !!props.selectedId && !connected.value.has(d.deviceId),
            motion: props.motion,
            ports: monitorPorts(d.deviceId, relevant.value, layout.value.positions),
          },
        })),
      ],
)
const byId = computed(() => new Map(props.devices.map((d) => [d.deviceId, d])))
function edgeState(relation: Relation) {
  const source = byId.value.get(relation.sourceDeviceId),
    target = byId.value.get(relation.targetDeviceId)
  const tones = [
    source ? monitorTone(source, props.now) : 'unknown',
    target ? monitorTone(target, props.now) : 'unknown',
  ]
  return tones.includes('fault')
    ? 'fault'
    : tones.includes('unknown')
      ? 'unknown'
      : tones.includes('warning')
        ? 'warning'
        : 'healthy'
}
const edges = computed<Edge[]>(() =>
  grouped.value
    ? []
    : relevant.value.map((r) => ({
        id: r.relationId,
        source: r.sourceDeviceId,
        target: r.targetDeviceId,
        sourceHandle: 'out:' + r.relationId,
        targetHandle: 'in:' + r.relationId,
        type: 'monitor',
        animated: false,
        data: {
          tone: edgeState(r),
          flowing: props.motion && edgeState(r) === 'healthy',
          focused: r.sourceDeviceId === props.selectedId || r.targetDeviceId === props.selectedId,
        },
      })),
)
function statusText(d: Device) {
  if (d.connectivityStatus !== 'ONLINE') return label(d.connectivityStatus)
  if (d.healthAvailability === 'AVAILABLE' && d.healthStatus === 'FAULT')
    return label(d.healthStatus)
  const tone = monitorTone(d, props.now)
  return (
    cameraSignal(d, props.now)?.text ??
    (tone === 'unknown' ? '健康待核查' : tone === 'warning' ? '需关注' : '在线')
  )
}
const abnormal = computed(() =>
  props.devices.filter((d) => ['warning', 'fault'].includes(monitorTone(d, props.now))),
)
let lastLocated = ''
function frame(target?: Device) {
  const size = root.value?.clientWidth ?? window.innerWidth
  const positions = Array.from(layout.value.positions.values())
  const wide =
    positions.length > 0 &&
    (Math.max(...positions.map((p) => p.x)) - Math.min(...positions.map((p) => p.x)) + 220 > size ||
      Math.max(...positions.map((p) => p.y)) - Math.min(...positions.map((p) => p.y)) + 145 >
        (root.value?.clientHeight ?? 400))
  const focus =
    target ??
    (wide ? (byId.value.get(props.selectedId) ?? abnormal.value[0] ?? props.devices[0]) : undefined)
  const id =
    focus && (!grouped.value || target)
      ? grouped.value
        ? 'area:' + focus.areaId
        : focus.deviceId
      : undefined
  void flow.value?.fitView({
    nodes: id ? [{ id }] : undefined,
    minZoom: 1,
    maxZoom: 1,
    padding: '4%',
  })
}
function locate() {
  const items = abnormal.value
  const next = items.length
    ? items[(items.findIndex((d) => d.deviceId === lastLocated) + 1) % items.length]
    : undefined
  lastLocated = next?.deviceId ?? ''
  frame(next)
}
watch(grouped, () => frame(), { flush: 'post' })
function initialize(instance: VueFlowInstance) {
  flow.value = instance
  frame()
}
defineExpose({ locate })
</script>
<template>
  <div ref="root" class="monitor-graph" aria-label="设备状态拓扑画布">
    <VueFlow
      :nodes="nodes"
      :edges="edges"
      :nodes-draggable="false"
      :nodes-connectable="false"
      :edges-reconnectable="false"
      :min-zoom="1"
      :max-zoom="1.8"
      @init="initialize"
      @node-click="
        $event.node.type === 'area'
          ? $emit('area', String($event.node.data.areaId))
          : $emit('select', $event.node.id)
      "
    >
      <template #node-monitor="node"
        ><MonitorDeviceNode
          :data="
            node.data as {
              device: Device
              tone: string
              state: string
              changed: boolean
              heartbeat: boolean
              dimmed: boolean
              motion?: boolean
              ports: { incoming: MonitorPort[]; outgoing: MonitorPort[] }
            }
          "
          :selected="node.selected"
      /></template>
      <template #edge-monitor="edge"><MonitorRelationEdge v-bind="edge" /></template>
      <template #node-section="node"
        ><div class="monitor-topology-section">
          <span>{{ node.data.label }}</span>
        </div></template
      >
      <template #node-area="node"
        ><div class="monitor-area-node">
          <Layers :size="25" /><strong :title="String(node.data.name)">{{ node.data.name }}</strong
          ><span>本页 {{ node.data.count }} 台 · 离线 {{ node.data.offline }} 台</span
          ><small>需处理 {{ node.data.alerts }} 台 · 展开区域</small>
        </div></template
      >
      <Background color="#bcd9cf" :gap="20" /><Controls :show-interactive="false" /><MiniMap
        :pannable="true"
        :zoomable="true"
      />
    </VueFlow>
    <div class="monitor-legend">
      <span><i class="monitor-status-dot online"></i>正常</span
      ><span><i class="monitor-status-dot offline"></i>离线／故障</span
      ><span><i class="monitor-status-dot warning"></i>需关注</span
      ><span><i class="monitor-status-dot unknown"></i>待核对</span>
    </div>
  </div>
</template>
