<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { CalendarDays } from 'lucide-vue-next'
import FilterPopover from './FilterPopover.vue'
const props = withDefaults(defineProps<{ from: string; to: string; label?: string }>(), {
  label: '全部时间',
})
const emit = defineEmits<{ change: [range: { from: string; to: string }] }>()
const draft = reactive({ from: '', to: '' }),
  error = ref('')
function local(value: string) {
  if (!value) return ''
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return ''
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}
const active = computed(() => !!(props.from || props.to))
const title = computed(() => {
  if (!active.value) return props.label
  const short = (value: string) => {
    const date = new Date(value)
    return Number.isFinite(date.getTime()) ? `${date.getMonth() + 1}/${date.getDate()}` : '待选择'
  }
  return `${props.from ? short(props.from) : '不限'} – ${props.to ? short(props.to) : '至今'}`
})
function resetDraft() {
  draft.from = local(props.from)
  draft.to = local(props.to)
  error.value = ''
}
function apply(close: () => void) {
  if (
    (draft.from && !Number.isFinite(Date.parse(draft.from))) ||
    (draft.to && !Number.isFinite(Date.parse(draft.to)))
  ) {
    error.value = '请选择有效的时间'
    return
  }
  if (draft.from && draft.to && Date.parse(draft.from) > Date.parse(draft.to)) {
    error.value = '结束时间不能早于开始时间'
    return
  }
  emit('change', { ...draft })
  close()
}
function preset(days: number, close: () => void) {
  const end = new Date(),
    start = new Date(end)
  start.setHours(0, 0, 0, 0)
  start.setDate(start.getDate() - (days - 1))
  emit('change', { from: local(start.toISOString()), to: local(end.toISOString()) })
  close()
}
function clear(close: () => void) {
  emit('change', { from: '', to: '' })
  close()
}
</script>
<template>
  <FilterPopover :label="title" :active="active" @opened="resetDraft">
    <template #icon><CalendarDays :size="16" aria-hidden="true" /></template>
    <template #default="{ close }">
      <div class="queue-range-presets" role="group" aria-label="快捷时间">
        <button type="button" @click="preset(1, close)">今天</button>
        <button type="button" @click="preset(7, close)">近 7 天</button>
        <button type="button" @click="preset(30, close)">近 30 天</button>
      </div>
      <form class="queue-range-form" @submit.prevent="apply(close)">
        <label
          >开始时间<input v-model="draft.from" aria-label="开始时间" type="datetime-local"
        /></label>
        <label
          >结束时间<input v-model="draft.to" aria-label="结束时间" type="datetime-local"
        /></label>
        <p v-if="error" class="queue-filter-error" role="alert">{{ error }}</p>
        <div class="queue-range-actions">
          <button type="button" class="link" @click="clear(close)">不限时间</button
          ><button class="primary" type="submit">应用</button>
        </div>
      </form>
    </template>
  </FilterPopover>
</template>
