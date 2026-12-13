<script setup lang="ts">
import { computed, watch } from 'vue'
import { Cctv, ArrowUpRight, VideoOff } from 'lucide-vue-next'
import { allowed, type Device } from '../video'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
import ReadState from './ReadState.vue'
import ValueBadge from './ValueBadge.vue'
import CameraObservation from './CameraObservation.vue'
import LiveCameraPreview from './LiveCameraPreview.vue'

const props = defineProps<{ devices: Device[]; selectedId: string; revision: number }>()
const emit = defineEmits<{ select: [id: string] }>()
const cameras = computed(() => props.devices.filter((d) => d.deviceType === 'IPC'))
const read = useScopedRead((signal) =>
  scopedSnapshot<Device>('/devices/' + encodeURIComponent(props.selectedId), { signal }),
)
function sourceLabel(device: Device) {
  if (device.managedSource === 'HIKVISION') return '海康实机'
  if (device.managedSource === 'SIMULATOR') return '模拟设备'
  return '来源待核实'
}
const previewUnavailable = computed(() => {
  const camera = read.data.value
  if (!camera || camera.deviceType !== 'IPC') return '请选择摄像机查看实时画面'
  if (camera.managedSource === 'SIMULATOR') return '模拟摄像机不提供实时画面'
  if (camera.managedSource !== 'HIKVISION') return '尚未确认视频来源'
  if (camera.assetStatus !== 'IN_SERVICE') return '设备未投用，暂时无法预览'
  if (!camera.cameraConnection?.enabled) return '采集未启用，暂时无法预览'
  // Sampling and browser playback are independent. The preview endpoint authorizes each attempt.
  return ''
})
watch(
  () => cameras.value.map((d) => d.deviceId).join(','),
  () => {
    if (
      !props.selectedId ||
      props.devices.some((d) => d.deviceId === props.selectedId && d.deviceType !== 'IPC')
    ) {
      const first = cameras.value.find((d) => d.managedSource === 'HIKVISION') ?? cameras.value[0]
      if (first) emit('select', first.deviceId)
    }
  },
  { immediate: true },
)
watch(
  () => props.selectedId,
  () => {
    read.clear()
    if (props.selectedId) void read.refresh()
  },
  { immediate: true },
)
watch(
  () => props.revision,
  () => {
    if (props.selectedId && !read.loading.value) void read.refresh()
  },
)
</script>
<template>
  <section class="monitor-video" aria-label="园区摄像机实时视频">
    <div class="monitor-video-main">
      <ReadState :status="read.status.value" :error="read.error.value" @retry="read.refresh()" />
      <template v-if="read.data.value">
        <div class="monitor-video-device">
          <div>
            <strong>{{ read.data.value.name }}</strong>
            <span class="monitor-camera-source">{{ sourceLabel(read.data.value) }}</span>
            <ValueBadge :value="read.data.value.connectivityStatus" />
          </div>
          <p>{{ read.data.value.areaName || '位置待核对' }}</p>
          <nav aria-label="当前摄像机操作">
            <RouterLink
              v-if="allowed('workorder.create').value"
              :to="{ path: '/workorders', query: { create: 'true', deviceId: selectedId } }"
              >创建维修工单<ArrowUpRight :size="13"
            /></RouterLink>
            <RouterLink :to="{ path: '/devices', query: { id: selectedId, view: 'topology' } }"
              >查看拓扑<ArrowUpRight :size="13"
            /></RouterLink>
            <RouterLink
              v-if="allowed('incident.read').value"
              :to="'/alarms?deviceId=' + encodeURIComponent(selectedId)"
              >关联异常<ArrowUpRight :size="13"
            /></RouterLink>
            <RouterLink
              v-if="allowed('workorder.read').value"
              :to="'/workorders?deviceId=' + encodeURIComponent(selectedId)"
              >维修记录<ArrowUpRight :size="13"
            /></RouterLink>
          </nav>
        </div>

        <CameraObservation :device="read.data.value" />
        <LiveCameraPreview
          v-if="!previewUnavailable"
          :key="read.data.value.deviceId"
          :device="read.data.value"
        />
        <div v-else class="monitor-video-placeholder" role="status">
          <VideoOff :size="30" aria-hidden="true" />
          <strong>{{ previewUnavailable }}</strong>
          <p v-if="read.data.value.managedSource === 'SIMULATOR'">
            平台根据模拟器上报的心跳和状态数据判断异常。
          </p>
        </div>
      </template>
      <p v-else-if="!selectedId" class="video-muted">当前范围暂无摄像机，请调整区域或筛选条件。</p>
    </div>
    <aside class="monitor-video-cameras" aria-label="摄像机列表">
      <h2>
        摄像机 <span>{{ cameras.length }}</span>
      </h2>
      <button
        v-for="camera in cameras"
        :key="camera.deviceId"
        class="monitor-camera-item"
        :class="{ active: selectedId === camera.deviceId }"
        :aria-pressed="selectedId === camera.deviceId"
        @click="emit('select', camera.deviceId)"
      >
        <Cctv :size="19" /><span
          ><strong>{{ camera.name }}</strong
          ><small>{{ sourceLabel(camera) }} · {{ camera.areaName || '位置待核对' }}</small></span
        ><ValueBadge :value="camera.connectivityStatus" />
      </button>
    </aside>
  </section>
</template>
<style scoped>
.monitor-video {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 248px;
  gap: 20px;
  align-items: start;
  min-height: 0;
  padding: 0 0 16px;
}
.monitor-video-main {
  min-width: 0;
  container-type: inline-size;
}
.monitor-video-placeholder {
  min-height: clamp(180px, 36cqi, 320px);
  border: 1px dashed var(--border);
  border-radius: var(--radius-panel);
  background: var(--surface-tint);
  color: var(--text-muted);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  gap: 12px;
  padding: 24px;
  text-align: center;
}
.monitor-video-placeholder strong {
  color: var(--text);
  font-weight: 550;
}
.monitor-video-placeholder p {
  margin: 0;
  font-size: var(--type-list);
}
.monitor-video-device {
  padding: 0 0 14px;
  overflow-wrap: anywhere;
}
.monitor-video-device strong {
  font-size: 18px;
  font-weight: 600;
}
.monitor-video-device > div,
nav {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
}
.monitor-video-device nav {
  gap: 8px 18px;
  margin-top: 12px;
}
.monitor-camera-source {
  color: var(--text-muted);
  font-size: var(--type-list);
  border-left: 1px solid var(--border);
  padding-left: 12px;
}
.monitor-video-device p {
  color: var(--text-muted);
  font-size: var(--type-list);
  margin: 4px 0 0;
}
nav a {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: var(--type-list);
}
.monitor-video-main :deep(.camera-observation) {
  margin: 0 0 16px;
  background: var(--surface-tint);
  border-color: var(--border);
}
.monitor-video-main :deep(.camera-observation h3) {
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.monitor-video-main :deep(.camera-observation .video-muted) {
  font-size: var(--type-label);
  margin: 12px 0 0;
}
.monitor-video-main :deep(.camera-observation dl) {
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 20px;
}
.monitor-video-main :deep(.camera-observation dl > div) {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  justify-content: start;
  gap: 8px;
}
.monitor-video-main :deep(.camera-observation dd) {
  text-align: left;
}
.monitor-video-cameras {
  min-width: 0;
  border-left: 1px solid var(--border);
  padding-left: 16px;
}
.monitor-video-cameras h2 {
  font-size: var(--type-body);
  margin: 0 0 14px;
}
.monitor-video-cameras h2 span {
  color: var(--text-muted);
  font-weight: 400;
  margin-left: 6px;
}
.monitor-camera-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 16px 12px;
  border: 1px solid transparent;
  border-radius: 9px;
  margin-bottom: 10px;
  background: transparent;
  text-align: left;
  color: var(--text);
}
.monitor-camera-item:hover,
.monitor-camera-item.active {
  background: var(--accent-soft);
  border-color: var(--border);
}
.monitor-camera-item > span:first-of-type {
  flex: 1;
  min-width: 0;
}
.monitor-camera-item strong,
.monitor-camera-item small {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.monitor-camera-item strong {
  font-size: var(--type-body);
  font-weight: 500;
}
.monitor-camera-item small {
  margin: 5px 0 0;
  color: var(--text-muted);
  font-size: var(--type-list);
}
@container (max-width: 440px) {
  .monitor-video-main :deep(.camera-observation dl) {
    grid-template-columns: minmax(0, 1fr);
    gap: 8px;
  }
  .monitor-video-main :deep(.camera-observation dl > div) {
    grid-template-columns: auto minmax(0, 1fr);
  }
  .monitor-video-main :deep(.camera-observation dd) {
    text-align: right;
  }
  .monitor-video-main :deep(.live-cover) {
    gap: 6px;
    padding: 8px;
    overflow: auto;
  }
}
@media (max-width: 1250px) {
  .monitor-video {
    grid-template-columns: minmax(0, 1fr);
  }
  .monitor-video-cameras {
    border-left: 0;
    padding-left: 0;
  }
}
</style>
