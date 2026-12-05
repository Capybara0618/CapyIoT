<script setup lang="ts">
import type { Device } from '../video'
defineProps<{ device: Pick<Device, 'managedSource'> }>()
</script>
<template>
  <span class="device-source" :class="{ physical: device.managedSource === 'HIKVISION' }">{{
    device.managedSource === 'HIKVISION'
      ? '真实设备'
      : device.managedSource === 'SIMULATOR'
        ? '模拟设备'
        : '来源待核对'
  }}</span>
</template>
<style scoped>
.device-source {
  display: inline-flex;
  padding: 2px 7px;
  border-radius: 4px;
  background: var(--bg);
  color: var(--text-muted);
  font-size: 11px;
  line-height: 1.6;
}
.physical {
  background: #eaf5ef;
  color: #2b7755;
}
</style>
