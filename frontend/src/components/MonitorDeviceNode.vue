<script setup lang="ts">
import { Handle, Position } from '@xyflow/vue'
import { Cctv, Network, Database } from 'lucide-vue-next'
import { label, type Device } from '../video'
defineProps<{
  data: { device: Device; changed: boolean; heartbeat: boolean; dimmed: boolean }
  selected?: boolean
}>()
</script>
<template>
  <div
    class="monitor-node"
    :class="[
      data.device.connectivityStatus.toLowerCase(),
      {
        selected,
        'node-changed': data.changed,
        'node-heartbeat': data.heartbeat,
        'node-dimmed': data.dimmed,
      },
    ]"
  >
    <Handle type="target" :position="Position.Top" :is-connectable="false" />
    <component
      :is="
        data.device.deviceType === 'IPC'
          ? Cctv
          : data.device.deviceType === 'SWITCH'
            ? Network
            : Database
      "
      :size="25"
      :stroke-width="1.5"
    />
    <div>
      <strong>{{ data.device.name }}</strong><span
        ><i class="monitor-status-dot" :class="data.device.connectivityStatus.toLowerCase()"></i
        >{{ label(data.device.connectivityStatus) }} · {{ data.device.assetCode }}</span
      ><small v-if="data.device.healthAvailability !== 'AVAILABLE'">健康待核查</small
      ><small
        v-else-if="['FAULT', 'WARNING'].includes(data.device.healthStatus)"
        class="monitor-health-alert"
        >{{ label(data.device.healthStatus) }}</small
      >
    </div>
    <Handle type="source" :position="Position.Bottom" :is-connectable="false" />
  </div>
</template>
