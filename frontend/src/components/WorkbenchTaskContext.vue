<script setup lang="ts">
import { computed, watch } from 'vue'
import { me, type Device, type Incident, type Order, type Issue, issueConditions } from '../video'
import { useScopedRead } from '../composables/useScopedRead'
import { scopedSnapshot } from '../scopedReads'
const props = defineProps<{ item: Incident | Order | Issue }>()
const candidateId = computed(() =>
  'candidateRootDeviceId' in props.item ? props.item.candidateRootDeviceId : null,
)
const device = useScopedRead((signal) =>
  scopedSnapshot<Device>('/devices/' + encodeURIComponent(candidateId.value!), { signal }),
)
watch(
  () => [candidateId.value, me.value?.permissionCodes.includes('device.read')],
  () => {
    device.clear()
    if (candidateId.value && me.value?.permissionCodes.includes('device.read'))
      void device.refresh()
  },
  { immediate: true },
)
const mainDevice = computed(() =>
  'deviceItems' in props.item
    ? props.item.deviceItems?.find((d) => d.deviceRole === 'MAIN')
    : undefined,
)
</script>
<template>
  <div v-if="'issueKey' in item" class="wb-task-context">
    <span
      >{{ item.devices[0]?.name
      }}{{ item.affectedCount > 1 ? ' 等 ' + item.affectedCount + ' 台' : '' }}</span
    >
    <span>{{
      [...new Set(item.devices.map((d) => d.areaPath || '位置待补充'))].join('、')
    }}</span><span>{{ item.affectedCount }} 台 · {{ issueConditions[item.currentCondition] }}</span>
  </div>
  <div v-else-if="candidateId" class="wb-task-context" title="候选设备尚不代表已确认故障根因">
    <span>候选设备</span
    ><span
      v-if="device.loading.value"
      class="wb-context-skeleton"
      aria-label="正在加载设备信息"
    ></span
    ><span v-else
      >{{ device.data.value?.name ?? candidateId
      }}<template v-if="device.data.value?.areaName">
        · {{ device.data.value.areaName }}</template
      ></span
    >
  </div>
  <div v-else-if="mainDevice" class="wb-task-context">
    <span>{{
      mainDevice.deviceNameSnapshot || mainDevice.assetCodeSnapshot || mainDevice.deviceId
    }}</span><span v-if="'deviceItems' in item && item.deviceItems.length > 1"
      >等 {{ item.deviceItems.length }} 台设备</span
    >
  </div>
</template>
