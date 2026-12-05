<script setup lang="ts">
import { computed, watch } from 'vue'
import { Cctv, ArrowUpRight } from 'lucide-vue-next'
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
            <strong>{{ read.data.value.name }}</strong><ValueBadge
              :value="read.data.value.connectivityStatus"
            />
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

        <LiveCameraPreview
          v-if="
            read.data.value.managedSource === 'HIKVISION' && read.data.value.deviceType === 'IPC'
          "
          :key="read.data.value.deviceId"
          :device="read.data.value"
        />
        <div v-else class="monitor-video-placeholder">
          <Cctv :size="36" />
          <p>暂无视频</p>
        </div>
        <CameraObservation :device="read.data.value" />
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
          ><small>{{ camera.areaName }}</small></span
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
}
.monitor-video-placeholder {
  min-height: 280px;
  aspect-ratio: 16/9;
  border-radius: 12px;
  background: #172335;
  color: #d9e4f4;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  gap: 12px;
  padding: 24px;
  text-align: center;
}
.monitor-video-placeholder h2,
.monitor-video-placeholder p {
  margin: 0;
}
.monitor-video-device {
  padding: 0 0 20px;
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
  gap: 16px;
}
.monitor-video-device nav {
  gap: 18px;
  margin-top: 16px;
}
.monitor-video-device p {
  color: var(--text-muted);
  font-size: 13px;
}
nav a {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 13px;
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
  border-left: 1px solid var(--border);
  padding-left: 16px;
}
.monitor-video-cameras h2 {
  font-size: 14px;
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
  font-size: 14px;
  font-weight: 500;
}
.monitor-camera-item small {
  margin: 5px 0;
  color: var(--text-muted);
  font-size: 13px;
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
