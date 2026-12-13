<script setup lang="ts">
import { Handle, Position } from '@xyflow/vue'
import { Database } from 'lucide-vue-next'
import type { Device } from '../video'
import type { MonitorPort } from '../deviceMonitor'
defineProps<{
  data: {
    device: Device
    tone: string
    state: string
    changed: boolean
    heartbeat: boolean
    dimmed: boolean
    motion?: boolean
    ports: { incoming: MonitorPort[]; outgoing: MonitorPort[] }
  }
  selected?: boolean
}>()
</script>
<template>
  <div
    class="monitor-node"
    :class="[
      data.device.connectivityStatus.toLowerCase(),
      'tone-' + data.tone,
      {
        selected,
        'node-changed': data.changed,
        'node-heartbeat': data.heartbeat,
        'node-dimmed': data.dimmed,
        'node-running': data.motion && data.tone === 'healthy',
      },
    ]"
  >
    <Handle
      v-for="port in data.ports.incoming"
      :id="port.id"
      :key="port.id"
      type="target"
      :position="Position.Top"
      :style="{ left: port.offset + '%' }"
      :is-connectable="false"
    />
    <span class="monitor-node-icon"
      ><Database v-if="data.device.deviceType === 'NVR'" :size="29" /><img
        v-else
        :src="data.device.deviceType === 'IPC' ? '/camera.svg' : '/switch.svg'"
        alt=""
        width="46"
    /></span>
    <div>
      <strong :title="data.device.name">{{ data.device.name }}</strong>
      <span class="monitor-node-state"><i class="monitor-status-dot"></i>{{ data.state }}</span>
    </div>
    <span class="monitor-node-beacon" aria-hidden="true"></span>
    <Handle
      v-for="port in data.ports.outgoing"
      :id="port.id"
      :key="port.id"
      type="source"
      :position="Position.Bottom"
      :style="{ left: port.offset + '%' }"
      :is-connectable="false"
    />
  </div>
</template>
