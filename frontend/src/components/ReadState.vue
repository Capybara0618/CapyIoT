<script setup lang="ts">
import { TriangleAlert, Inbox } from 'lucide-vue-next'
defineProps<{
  status: string
  error?: Error | null
  updatedAt?: string | null
  timeLabel?: string
}>()
defineEmits<{ retry: [] }>()
</script>
<template>
  <div v-if="status === 'loading'" class="read-skeleton" role="status" aria-busy="true">
    <span class="sr-only">正在加载</span>
    <div v-for="n in 4" :key="n" class="skeleton-row" aria-hidden="true">
      <span class="skeleton-symbol"></span><span class="skeleton-copy"><i></i><i></i></span
      ><span class="skeleton-tail"></span>
    </div>
  </div>
  <div
    v-else-if="status === 'refreshing' || status === 'ready'"
    class="read-refresh-slot"
    :class="{ active: status === 'refreshing' }"
  >
    <span v-if="status === 'refreshing'" role="status" class="sr-only">正在更新</span>
    <span v-if="status === 'refreshing'" class="read-refresh-track" aria-hidden="true"></span>
  </div>
  <p v-else-if="status === 'error' || status === 'stale'" class="read-state warning" role="status">
    <TriangleAlert :size="15" aria-hidden="true" />{{ error?.message ?? '数据需要更新' }}
    <button type="button" class="link" @click="$emit('retry')">刷新</button>
  </p>
  <p v-else-if="status === 'empty'" class="read-state read-empty">
    <Inbox :size="18" aria-hidden="true" />暂无记录
  </p>
</template>
