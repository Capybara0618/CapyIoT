<script setup lang="ts">
import { LoaderCircle, TriangleAlert, Inbox, Clock3 } from 'lucide-vue-next'
defineProps<{
  status: string
  error?: Error | null
  updatedAt?: string | null
  timeLabel?: string
}>()
defineEmits<{ retry: [] }>()
</script>
<template>
  <p v-if="status === 'loading'" class="read-state" role="status">
    <LoaderCircle :size="15" class="spinning" aria-hidden="true" />正在读取…
  </p>
  <p v-else-if="status === 'refreshing'" class="read-state" role="status">
    <LoaderCircle :size="15" class="spinning" aria-hidden="true" />后台更新中，保留上次结果
  </p>
  <p v-else-if="status === 'error' || status === 'stale'" class="read-state warning" role="status">
    <TriangleAlert :size="15" aria-hidden="true" />{{
      error?.message ?? '显示有时间限制的上次快照，请核对最新结果'
    }}
    <button type="button" class="link" @click="$emit('retry')">重试</button>
  </p>
  <p v-else-if="status === 'empty'" class="read-state read-empty">
    <Inbox :size="18" aria-hidden="true" />没有符合当前条件的记录。
  </p>
  <p v-if="updatedAt" class="video-muted read-time">
    <Clock3 :size="12" aria-hidden="true" />{{ timeLabel ?? '读取返回时间' }}：<time
      :datetime="updatedAt"
      >{{ new Date(updatedAt).toLocaleString() }}</time
    >
  </p>
</template>
