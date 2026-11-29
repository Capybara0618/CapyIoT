<script setup lang="ts" generic="T extends string | string[]">
import { computed, ref, watch } from 'vue'
import { core, query, type Device, type Page } from '../video'
import { currentParkId } from '../authorization'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'

const props = withDefaults(
  defineProps<{
    modelValue: T
    multiple?: boolean
    deviceType?: string
    label?: string
    activeOnly?: boolean
  }>(),
  { multiple: false, label: '选择设备', deviceType: '', activeOnly: true },
)
const emit = defineEmits<{
  'update:modelValue': [value: T]
  resolved: [devices: Device[]]
}>()
const open = ref(false),
  keyword = ref(''),
  page = ref(1),
  selected = ref<Device[]>([])
const selectedIds = computed<string[]>(() =>
  Array.isArray(props.modelValue)
    ? props.modelValue
    : props.modelValue
      ? [String(props.modelValue)]
      : [],
)
const reading = useScopedRead(
  (signal) =>
    scopedSnapshot<Page<Device>>(
      '/devices?' +
        query({
          keyword: keyword.value,
          deviceType: props.deviceType,
          parkId: currentParkId.value ?? undefined,
          page: page.value,
          size: 20,
        }),
      { signal },
    ),
  (result) => result.items.length === 0,
)
const rows = reading.data
async function search(next = 1) {
  page.value = next
  await reading.refresh(true)
}
async function reveal() {
  open.value = !open.value
  if (open.value) await search()
}
function choose(device: Device) {
  if (props.activeOnly && device.assetStatus === 'RETIRED') return
  const ids = selectedIds.value
  emit(
    'update:modelValue',
    (props.multiple
      ? ids.includes(device.deviceId)
        ? ids.filter((id) => id !== device.deviceId)
        : [...ids, device.deviceId]
      : device.deviceId) as T,
  )
  if (!props.multiple) open.value = false
}
function remove(id: string) {
  emit('update:modelValue', (props.multiple ? selectedIds.value.filter((v) => v !== id) : '') as T)
}
let generation = 0
watch(
  selectedIds,
  async (ids) => {
    const current = ++generation
    const resolved = await Promise.all(
      ids.map((id) => core<Device>('/devices/' + encodeURIComponent(id)).catch(() => null)),
    )
    if (current !== generation) return
    selected.value = resolved.filter((d): d is Device => !!d)
    emit('resolved', selected.value)
  },
  { immediate: true },
)
watch(
  () => props.deviceType,
  () => {
    if (open.value) void search()
  },
)
</script>

<template>
  <div class="device-picker">
    <button type="button" :aria-expanded="open" @click="reveal">
      {{ label }} · {{ selectedIds.length ? '已选 ' + selectedIds.length + ' 台' : '搜索设备' }}
    </button>
    <div v-if="selectedIds.length" class="video-muted">
      <span v-for="id in selectedIds" :key="id"
        >{{ selected.find((d) => d.deviceId === id)?.name ?? id }}
        <button type="button" class="link" :aria-label="'移除设备 ' + id" @click="remove(id)">
          移除
        </button>
      </span>
    </div>
    <section v-if="open" class="video-panel" :aria-label="label + '候选'">
      <div class="video-toolbar">
        <input
          v-model="keyword"
          :aria-label="label + '搜索'"
          placeholder="名称或资产编号"
          @keydown.enter.prevent="search()"
        /><button type="button" @click="search()">查询候选</button>
      </div>
      <p v-if="reading.loading.value" role="status">正在读取设备…</p>
      <p v-if="reading.error.value" class="video-error" role="alert">
        {{ reading.error.value.message }} <button type="button" @click="search(page)">重试</button>
      </p>
      <ul class="device-candidates">
        <li v-for="d in rows?.items" :key="d.deviceId">
          <button
            type="button"
            :aria-pressed="selectedIds.includes(d.deviceId)"
            :disabled="activeOnly && d.assetStatus === 'RETIRED'"
            @click="choose(d)"
          >
            {{ selectedIds.includes(d.deviceId) ? '已选 · ' : '' }}{{ d.name }} ·
            {{ d.assetCode }} · {{ d.areaName }}
          </button>
        </li>
      </ul>
      <p v-if="reading.status.value === 'empty'">没有符合条件的设备。</p>
      <div class="video-pager">
        <span>共 {{ rows?.total ?? '—' }} 台 · 第 {{ page }} 页</span
        ><button
          type="button"
          :disabled="page <= 1 || reading.loading.value"
          @click="search(page - 1)"
        >
          上一页候选</button
        ><button
          type="button"
          :disabled="!rows || page * rows.size >= rows.total || reading.loading.value"
          @click="search(page + 1)"
        >
          下一页候选
        </button>
      </div>
    </section>
  </div>
</template>
