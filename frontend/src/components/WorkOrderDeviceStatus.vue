<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { MapPin, RefreshCw, ArrowUpRight } from 'lucide-vue-next'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
import { type Device, type DeviceItem, type Issue, type Page } from '../video'
import ReadState from './ReadState.vue'
import CameraObservation from './CameraObservation.vue'
import DeviceSourceBadge from './DeviceSourceBadge.vue'
import ValueBadge from './ValueBadge.vue'

const props = defineProps<{ devices: DeviceItem[] }>()
const selectedId = ref('')
const device = useScopedRead((signal) =>
  scopedSnapshot<Device>('/devices/' + encodeURIComponent(selectedId.value), { signal }),
)
const issues = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Issue>>(
      '/issues?stage=ACTIVE&deviceId=' + encodeURIComponent(selectedId.value) + '&size=2',
      { signal },
    ),
  (value) => !value.items.length,
)
const refreshing = computed(() => device.loading.value || issues.loading.value)
async function refresh() {
  if (selectedId.value) await Promise.allSettled([device.refresh(), issues.refresh()])
}
watch(
  () => props.devices.map((item) => item.deviceId).join(','),
  () => {
    if (!props.devices.some((item) => item.deviceId === selectedId.value))
      selectedId.value =
        props.devices.find((item) => item.deviceRole === 'MAIN')?.deviceId ??
        props.devices[0]?.deviceId ??
        ''
  },
  { immediate: true },
)
watch(
  selectedId,
  () => {
    device.clear()
    issues.clear()
    void refresh()
  },
  { immediate: true },
)
</script>
<template>
  <section class="work-device-status" aria-label="维修设备现状">
    <header>
      <h2>设备现状</h2>
      <button class="link" :disabled="refreshing" aria-label="刷新设备状态" @click="refresh">
        <RefreshCw :size="14" />刷新
      </button>
    </header>
    <select v-if="devices.length > 1" v-model="selectedId" aria-label="查看维修设备">
      <option v-for="item in devices" :key="item.deviceId" :value="item.deviceId">
        {{ item.deviceNameSnapshot }} · {{ item.assetCodeSnapshot }}
      </option>
    </select>
    <ReadState
      :status="device.status.value"
      :error="device.error.value"
      @retry="device.refresh()"
    />
    <template v-if="device.data.value">
      <div class="work-device-status-heading">
        <strong>{{ device.data.value.name }}</strong>
        <DeviceSourceBadge :device="device.data.value" />
        <ValueBadge :value="device.data.value.connectivityStatus" />
        <ValueBadge
          v-if="device.data.value.healthAvailability === 'AVAILABLE'"
          :value="device.data.value.healthStatus"
        />
        <span v-else>健康待核查</span>
      </div>
      <p class="work-device-location">
        <MapPin :size="15" />{{ device.data.value.areaName || '位置待核对' }}
      </p>
      <RouterLink :to="'/devices?id=' + encodeURIComponent(selectedId)"
        >查看设备详情<ArrowUpRight :size="14"
      /></RouterLink>
      <RouterLink
        v-if="
          device.data.value.managedSource === 'HIKVISION' && device.data.value.deviceType === 'IPC'
        "
        :to="{ path: '/devices', query: { id: selectedId, view: 'video' } }"
        >查看实时视频<ArrowUpRight :size="14"
      /></RouterLink>
      <CameraObservation :device="device.data.value" />
    </template>
    <div class="work-device-issues">
      <h3>当前异常</h3>
      <p v-if="issues.status.value === 'empty'">暂无当前异常</p>
      <ReadState
        v-else
        :status="issues.status.value"
        :error="issues.error.value"
        @retry="issues.refresh()"
      />
      <RouterLink
        v-for="issue in issues.data.value?.items"
        :key="issue.issueKey"
        :to="'/alarms?issueKey=' + encodeURIComponent(issue.issueKey)"
      >
        {{ issue.title }}<ArrowUpRight :size="14" />
      </RouterLink>
      <RouterLink
        v-if="(issues.data.value?.total ?? 0) > 2"
        :to="'/alarms?deviceId=' + encodeURIComponent(selectedId)"
        >查看全部异常</RouterLink
      >
    </div>
  </section>
</template>
<style scoped>
.work-device-status {
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 18px;
  margin: 20px 0;
}
.work-device-status header,
.work-device-status-heading {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.work-device-status header {
  justify-content: space-between;
  margin-bottom: 12px;
}
.work-device-status h2,
.work-device-status h3 {
  margin: 0;
}
.work-device-status h3 {
  font-size: 14px;
}
.work-device-status select {
  width: 100%;
  margin-bottom: 12px;
}
.work-device-status a,
.work-device-status button,
.work-device-location {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.work-device-location {
  color: var(--text-muted);
}
.work-device-issues {
  display: grid;
  gap: 10px;
  border-top: 1px solid var(--border);
  margin-top: 16px;
  padding-top: 16px;
}
.work-device-issues p {
  color: var(--text-muted);
  margin: 0;
}
</style>
