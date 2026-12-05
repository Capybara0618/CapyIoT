<script setup lang="ts">
import { watch } from 'vue'
import { type Device, me } from '../video'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
const props = withDefaults(
  defineProps<{ deviceId: string; link?: boolean; showLocation?: boolean }>(),
  { link: true, showLocation: true },
)
const read = useScopedRead((signal) =>
  scopedSnapshot<Device>('/devices/' + encodeURIComponent(props.deviceId), { signal }),
)
watch(
  () => [props.deviceId, me.value?.permissionCodes.includes('device.read')],
  () => {
    read.clear()
    if (props.deviceId && me.value?.permissionCodes.includes('device.read')) void read.refresh()
  },
  { immediate: true },
)
</script>
<template>
  <span class="incident-device-ref">
    <span
      v-if="read.loading.value"
      class="incident-device-placeholder"
      role="status"
      aria-label="正在加载设备名称"
    ></span>
    <template v-else
      ><RouterLink
        v-if="link && read.data.value"
        :to="'/devices?id=' + encodeURIComponent(deviceId)"
        >{{ read.data.value.name }}</RouterLink
      ><span v-else>{{ read.data.value?.name ?? '设备信息待核对' }}</span
      ><span v-if="showLocation && read.data.value?.areaName" class="incident-location">{{
        read.data.value.areaName
      }}</span
      ><button v-if="read.error.value" class="link" type="button" @click="read.refresh()">
        重试
      </button></template
    >
  </span>
</template>
