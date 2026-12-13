import { computed, onScopeDispose, ref, watch } from 'vue'
import type { Device } from '../video'

export function cameraActive(d: Device, now: number) {
  const o = d.cameraObservation
  return !!(
    o &&
    d.assetStatus === 'IN_SERVICE' &&
    d.cameraConnection?.enabled &&
    o.collectorId === d.cameraConnection.collectorId &&
    o.monitoringStatus === 'RUNNING' &&
    Date.parse(o.checkedAt) + 60000 > now
  )
}

export function cameraSignal(d: Device, now: number) {
  if (d.managedSource !== 'HIKVISION' || d.deviceType !== 'IPC') return null
  if (d.assetStatus !== 'IN_SERVICE' || d.cameraConnection?.enabled === false)
    return { text: '检测未启用', tone: 'unknown' as const }
  if (!cameraActive(d, now))
    return { text: d.cameraObservation ? '检测已过期' : '等待检测', tone: 'unknown' as const }
  const { deviceAccess, streamStatus } = d.cameraObservation!
  if (deviceAccess !== 'AVAILABLE')
    return {
      text:
        deviceAccess === 'AUTH_FAILED'
          ? '设备认证失败'
          : deviceAccess === 'UNREACHABLE'
            ? '无法访问'
            : '访问待核实',
      tone: 'warning' as const,
    }
  if (streamStatus === 'AVAILABLE') return null
  return {
    text:
      streamStatus === 'AUTH_FAILED'
        ? '取流认证失败'
        : streamStatus === 'UNAVAILABLE'
          ? '取流失败'
          : '取流待核实',
    tone: 'warning' as const,
  }
}

// One expiry alarm per visible dataset, independent of auto-refresh.
export function useCameraClock(devices: () => Device[]) {
  const now = ref(Date.now())
  let alarm: ReturnType<typeof setTimeout> | undefined
  const expires = computed(() =>
    devices().flatMap((d) =>
      d.cameraObservation ? [Date.parse(d.cameraObservation.checkedAt) + 60000] : [],
    ),
  )
  function schedule() {
    clearTimeout(alarm)
    now.value = Date.now()
    const next = Math.min(...expires.value.filter((t) => t > now.value))
    if (Number.isFinite(next)) alarm = setTimeout(schedule, Math.min(next - now.value, 60000))
  }
  watch(expires, schedule, { immediate: true })
  onScopeDispose(() => clearTimeout(alarm))
  return now
}
