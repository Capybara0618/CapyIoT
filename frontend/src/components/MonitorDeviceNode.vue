<script setup lang="ts">
import { Handle, Position } from '@xyflow/vue'
import { Cctv, Network, Database } from 'lucide-vue-next'
import { label, type Device } from '../video'
import { monitorTone, type MonitorPort } from '../deviceMonitor'
defineProps<{
  data: {
    device: Device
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
      'tone-' + monitorTone(data.device),
      {
        selected,
        'node-changed': data.changed,
        'node-heartbeat': data.heartbeat,
        'node-dimmed': data.dimmed,
        'node-running': data.motion && monitorTone(data.device) === 'healthy',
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
      ><component
        :is="
          data.device.deviceType === 'IPC'
            ? Cctv
            : data.device.deviceType === 'SWITCH'
              ? Network
              : Database
        "
        :size="28"
        :stroke-width="1.5"
    /></span>
    <div>
      <strong>{{ data.device.name }}</strong><span class="monitor-node-state"
        ><i class="monitor-status-dot" :class="data.device.connectivityStatus.toLowerCase()"></i
        >{{ label(data.device.connectivityStatus)
        }}<span v-if="data.device.healthAvailability === 'AVAILABLE'" class="monitor-node-health">
          · {{ label(data.device.healthStatus) }}</span
        ></span
      ><small v-if="data.device.healthAvailability !== 'AVAILABLE'">健康待核查</small
      ><small
        v-else-if="['FAULT', 'WARNING'].includes(data.device.healthStatus)"
        class="monitor-health-alert"
        >{{ label(data.device.healthStatus) }}</small
      >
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
