<script setup lang="ts">
import { computed } from 'vue'
import type { Device } from '../video'
import { formatTime } from '../domain'
import { cameraActive, cameraSignal, useCameraClock } from '../composables/useCameraSignal'
const props = defineProps<{ device: Device }>()
const observation = computed(() => props.device.cameraObservation)
const now = useCameraClock(() => [props.device])
const active = computed(() => cameraActive(props.device, now.value))
const signal = computed(() => cameraSignal(props.device, now.value))
function access(value?: string) {
  return (
    (
      {
        AVAILABLE: '可访问',
        UNREACHABLE: '无法访问',
        AUTH_FAILED: '认证失败',
        ERROR: '接口或身份待核查',
        VERIFYING: '正在复核',
      } as Record<string, string>
    )[value ?? ''] ?? '等待检测'
  )
}
function stream(value?: string) {
  return (
    (
      {
        AVAILABLE: '已收到视频数据',
        UNAVAILABLE: '取流失败',
        AUTH_FAILED: '取流认证失败',
        ERROR: '取流接口待核查',
        NOT_CHECKED: '尚未检测',
        VERIFYING: '正在复核',
      } as Record<string, string>
    )[value ?? ''] ?? '等待检测'
  )
}
</script>
<template>
  <section
    v-if="device.managedSource === 'HIKVISION'"
    class="camera-observation"
    aria-label="真实摄像头采集"
  >
    <h3>
      运行检测<span>{{
        device.assetStatus !== 'IN_SERVICE'
          ? '未投用'
          : !device.cameraConnection?.enabled
            ? '未启用'
            : active
              ? '持续检测中'
              : observation
                ? '监测中断'
                : '等待首次上报'
      }}</span>
    </h3>
    <div v-if="active && signal" class="finding">
      <strong>{{ signal.text }}</strong>
      <p v-if="signal.text === '取流认证失败'">请核对取流账号和预览权限。</p>
      <p v-else-if="signal.text === '取流失败'">请检查摄像机码流配置和网络连接。</p>
      <p v-else-if="signal.text === '无法访问'">请检查供电和上联网络。</p>
    </div>
    <dl>
      <div>
        <dt>设备访问</dt>
        <dd :class="{ good: active && observation?.deviceAccess === 'AVAILABLE' }">
          {{ active ? access(observation?.deviceAccess) : '状态待核实' }}
        </dd>
      </div>
      <div>
        <dt>视频取流</dt>
        <dd :class="{ good: active && observation?.streamStatus === 'AVAILABLE' }">
          {{ active ? stream(observation?.streamStatus) : '状态待核实' }}
        </dd>
      </div>
      <div>
        <dt>最近检测</dt>
        <dd>
          <time
            v-if="observation"
            :datetime="observation.checkedAt"
            :title="formatTime(observation.checkedAt)"
            >{{
              new Date(observation.checkedAt).toLocaleTimeString('zh-CN', { hour12: false })
            }}</time><span v-else>暂无结果</span>
        </dd>
      </div>
    </dl>
    <p class="video-muted">录像状态未核验</p>
  </section>
</template>
<style scoped>
.camera-observation {
  margin: 18px 0;
  padding: 16px;
  border: 1px solid var(--border, #dce3ee);
  border-radius: 12px;
  background: var(--surface, #fff);
}
h3 {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: 0 0 14px;
  font-size: 15px;
}
h3 span {
  font-size: var(--type-list);
  font-weight: 400;
  color: var(--text-muted);
}
.camera-observation dl {
  margin: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 16px;
  font-size: var(--type-body);
}
.camera-observation dl > div {
  display: grid;
  grid-template-columns: 82px minmax(0, 1fr);
  gap: 12px;
}
.camera-observation dt {
  white-space: nowrap;
  color: var(--text-muted);
}
dd {
  margin: 0;
  text-align: right;
  overflow-wrap: anywhere;
}
.good {
  color: #307b56;
}
.finding {
  margin: 12px 0 18px;
  padding: 13px 16px;
  border-radius: 14px;
  background: var(--warning-soft);
  color: #85420e;
}
.finding p {
  font-size: var(--type-list);
  margin-top: 4px;
}
.camera-observation > p {
  margin: 14px 0 0;
  font-size: var(--type-label);
}
</style>
