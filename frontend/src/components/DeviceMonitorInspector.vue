<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { X, Cctv, Database, ArrowUpRight, Clock3 } from 'lucide-vue-next'
import { allowed, label, issueStages, type Device, type Issue, type Page } from '../video'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
import { formatTime } from '../domain'
import ReadState from './ReadState.vue'
import DeviceReference from './DeviceReference.vue'
import ValueBadge from './ValueBadge.vue'
import CameraObservation from './CameraObservation.vue'
const props = defineProps<{ deviceId: string; revision: number }>()
defineEmits<{ close: []; context: [id: string]; manage: [id: string]; preview: [id: string] }>()
const tab = ref('overview'),
  canIncidents = allowed('incident.read')
const read = useScopedRead(async (signal) => {
  const result = await scopedSnapshot<Device>('/devices/' + encodeURIComponent(props.deviceId), {
    signal,
  })
  return {
    ...result,
    meta: { ...result.meta, validUntil: new Date(Date.now() + 20000).toISOString() },
  }
})
const faults = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Issue>>(
      '/issues?stage=ACTIVE&deviceId=' + encodeURIComponent(props.deviceId) + '&size=3',
      { signal },
    ),
  (r) => !r.items.length,
)
const device = read.data
defineExpose({
  inspection: computed(() =>
    ['ready', 'refreshing'].includes(read.status.value) ? device.value : null,
  ),
})
const upstream = computed(() =>
  device.value?.networkDependencies?.find((r) => r.targetDeviceId === props.deviceId),
)
watch(
  () => props.deviceId,
  () => {
    read.clear()
    faults.clear()
    tab.value = 'overview'
    void read.refresh()
    if (canIncidents.value) void faults.refresh()
  },
  { immediate: true },
)
watch(
  () => props.revision,
  () => {
    if (!read.loading.value) void read.refresh()
    if (canIncidents.value && !faults.loading.value) void faults.refresh()
  },
)
</script>
<template>
  <aside class="monitor-inspector" aria-label="设备详情">
    <header>
      <h2>设备详情</h2>
      <button class="link" aria-label="关闭设备详情" @click="$emit('close')">
        <X :size="18" />
      </button>
    </header>
    <ReadState :status="read.status.value" :error="read.error.value" @retry="read.refresh()" />
    <template v-if="device"
      ><div class="monitor-inspector-title">
        <span class="monitor-device-icon"
          ><Database v-if="device.deviceType === 'NVR'" :size="27" /><img
            v-else
            :src="device.deviceType === 'IPC' ? '/camera.svg' : '/switch.svg'"
            width="58"
            alt=""
        /></span>
        <div>
          <h3>{{ device.name }}</h3>
          <p>{{ device.assetCode }}</p>
        </div>
      </div>
      <div class="monitor-inspector-status">
        <ValueBadge :value="device.connectivityStatus" />
        <template v-if="device.managedSource !== 'HIKVISION' || device.healthStatus !== 'HEALTHY'">
          <ValueBadge
            v-if="device.healthAvailability === 'AVAILABLE'"
            :value="device.healthStatus"
          />
          <span v-else class="monitor-unknown-health">健康待核查</span></template
        >
      </div>
      <div class="monitor-inspector-tabs">
        <button :class="{ active: tab === 'overview' }" @click="tab = 'overview'">概览</button
        ><button :class="{ active: tab === 'records' }" @click="tab = 'records'">关联记录</button>
      </div>
      <template v-if="tab === 'overview'"
        ><CameraObservation :device="device" />
        <RouterLink
          v-if="allowed('agent.use').value"
          class="monitor-agent"
          :to="{ path: '/assistant', query: { deviceId } }"
          >让助手排查 <ArrowUpRight :size="17"
        /></RouterLink>
        <dl class="monitor-device-fields">
          <div>
            <dt>位置</dt>
            <dd>{{ device.areaName }}</dd>
          </div>
          <div>
            <dt>{{ device.managedSource === 'HIKVISION' ? '最近可访问' : '最近心跳' }}</dt>
            <dd>{{ formatTime(device.lastHeartbeatReceivedAt) }}</dd>
          </div>
          <div>
            <dt>最近数据</dt>
            <dd>{{ formatTime(device.lastBusinessDataReceivedAt) }}</dd>
          </div>
          <div>
            <dt>数据新鲜度</dt>
            <dd>{{ label(device.dataFreshness) }}</dd>
          </div>
          <div v-if="upstream">
            <dt>网络上游</dt>
            <dd>
              <DeviceReference
                :device-id="upstream.sourceDeviceId"
                :link="false"
                :show-location="false"
              />
            </dd>
          </div>
        </dl>

        <div class="monitor-primary-actions">
          <button
            v-if="device.deviceType === 'IPC' && device.managedSource === 'HIKVISION'"
            class="monitor-context-link"
            @click="$emit('preview', deviceId)"
          >
            <Cctv :size="16" />查看实时视频
          </button>
          <button class="monitor-context-link" @click="$emit('context', deviceId)">
            查看关联路径<ArrowUpRight :size="14" />
          </button>
        </div>
      </template>
      <section v-if="canIncidents" class="monitor-faults">
        <h3>异常处理</h3>
        <ReadState
          :status="faults.status.value"
          :error="faults.error.value"
          @retry="faults.refresh()"
        /><RouterLink
          v-for="incident in faults.data.value?.items"
          :key="incident.issueKey"
          :to="'/alarms?issueKey=' + encodeURIComponent(incident.issueKey)"
          class="monitor-fault-link"
          ><span>{{ incident.title }}</span
          ><span>{{ issueStages[incident.stage] }}</span></RouterLink
        ><RouterLink
          v-if="(faults.data.value?.total ?? 0) > 3"
          :to="'/alarms?deviceId=' + encodeURIComponent(deviceId)"
          >查看全部异常</RouterLink
        >
      </section>
      <div class="monitor-inspector-actions">
        <RouterLink
          v-if="allowed('workorder.create').value"
          :to="{ path: '/workorders', query: { create: 'true', deviceId } }"
          >创建维修工单<ArrowUpRight :size="14"
        /></RouterLink>
        <button @click="$emit('manage', deviceId)">设备资料<ArrowUpRight :size="14" /></button
        ><RouterLink :to="'/devices/manage?id=' + encodeURIComponent(deviceId) + '&tab=history'"
          ><Clock3 :size="14" />状态历史</RouterLink
        ><RouterLink
          v-if="tab === 'records'"
          :to="'/workorders?deviceId=' + encodeURIComponent(deviceId)"
          >维修记录<ArrowUpRight :size="14" /></RouterLink
        ><RouterLink
          v-if="tab === 'records'"
          :to="'/events?deviceId=' + encodeURIComponent(deviceId)"
          >设备事件<ArrowUpRight :size="14"
        /></RouterLink>
      </div>
    </template>
  </aside>
</template>
